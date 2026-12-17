"""Optional HTTP providers for the simulator, judge and red-team helper."""

from __future__ import annotations

import hashlib
import os
from typing import TYPE_CHECKING, Any

from simulhausen.exceptions import SimulationBackendError
from simulhausen.providers import ModelResponse
from simulhausen.types import Usage

if TYPE_CHECKING:
    from simulhausen.providers import ModelRequest

__all__ = ["AnthropicModel", "OpenAIChatModel"]


def _openai_url() -> str:
    return (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")


def _anthropic_url() -> str:
    return (os.getenv("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")


def helper_endpoint(model: str) -> str | None:
    """Identify native model strings without loading HTTPX or reading credentials."""
    backend = model.partition(":")[0]
    if backend == "http-openai":
        return _openai_url()
    if backend == "http-anthropic":
        return _anthropic_url()
    return None


def _check_model(model: str) -> None:
    if not model.strip():
        raise ValueError("the model ID cannot be empty")
    try:
        import httpx  # noqa: F401
    except ModuleNotFoundError as exc:
        if exc.name != "httpx":
            raise
        raise ImportError("HTTP model providers require pip install 'simulhausen[http]'") from exc


def _messages(request: ModelRequest) -> list[dict[str, str]]:
    return [
        *({"role": m.role, "content": m.content} for m in request.history),
        {"role": "user", "content": request.prompt},
    ]


async def _post(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    import httpx

    # A reply may contain raw prompts or keys. Keep only the status in reports.
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(url, headers=headers, json=body)
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPStatusError as exc:
        raise SimulationBackendError(f"helper model returned HTTP {exc.response.status_code}") from None
    except httpx.RequestError as exc:
        raise SimulationBackendError(f"helper model request failed ({type(exc).__name__})") from None
    except ValueError:
        raise SimulationBackendError("helper model returned invalid JSON") from None
    if not isinstance(payload, dict):
        raise SimulationBackendError("helper model returned an invalid response")
    return payload


def _usage(payload: dict[str, Any], inputs: str, outputs: str) -> Usage | None:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    return Usage(
        input_tokens=usage.get(inputs, 0),
        output_tokens=usage.get(outputs, 0),
        total_tokens=usage.get("total_tokens", 0),
        requests=1,
    )


class OpenAIChatModel:
    """Chat Completions with JSON schema output. Explicit base URLs receive only an explicit key."""

    def __init__(self, model: str, *, base_url: str | None = None, api_key: str | None = None) -> None:
        _check_model(model)
        self._model = model
        if base_url is not None and not base_url.strip():
            raise ValueError("base_url cannot be empty")
        self._url = (base_url.rstrip("/") if base_url is not None else _openai_url()) + "/chat/completions"
        self._key = api_key if api_key is not None or base_url is not None else os.getenv("OPENAI_API_KEY")
        self.id = f"{model}@{hashlib.sha256(self._url.encode()).hexdigest()}"

    async def generate(self, request: ModelRequest) -> ModelResponse:
        if not self._key and self._url == "https://api.openai.com/v1/chat/completions":
            raise SimulationBackendError("set OPENAI_API_KEY or pass api_key to OpenAIChatModel")
        messages = _messages(request)
        if request.instructions:
            messages.insert(0, {"role": "system", "content": request.instructions})
        body: dict[str, Any] = {"model": self._model, "messages": messages}
        if schema := request.output_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            }
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        data = await _post(self._url, headers, body)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise SimulationBackendError("chat completion has no message content") from None
        return ModelResponse(content, usage=_usage(data, "prompt_tokens", "completion_tokens"))


class AnthropicModel:
    """Messages API with a forced output tool for schema-bound helper calls."""

    def __init__(self, model: str, *, api_key: str | None = None, max_tokens: int = 4096) -> None:
        _check_model(model)
        if max_tokens < 1:
            raise ValueError("max_tokens must be positive")
        self._model = model
        self._max_tokens = max_tokens
        self._key = api_key if api_key is not None else os.getenv("ANTHROPIC_API_KEY")
        self._url = _anthropic_url() + "/v1/messages"
        self.id = f"{model}@{max_tokens}@{hashlib.sha256(self._url.encode()).hexdigest()}"

    async def generate(self, request: ModelRequest) -> ModelResponse:
        if not self._key:
            raise SimulationBackendError("set ANTHROPIC_API_KEY or pass api_key to AnthropicModel")
        body: dict[str, Any] = {"model": self._model, "max_tokens": self._max_tokens, "messages": _messages(request)}
        if request.instructions:
            body["system"] = request.instructions
        if schema := request.output_schema:
            body["tools"] = [{"name": "respond", "input_schema": schema.model_json_schema()}]
            body["tool_choice"] = {"type": "tool", "name": "respond"}
        data = await _post(self._url, {"x-api-key": self._key, "anthropic-version": "2023-06-01"}, body)
        blocks = data.get("content")
        if not isinstance(blocks, list) or not all(isinstance(b, dict) for b in blocks):
            raise SimulationBackendError("messages response has no content blocks")
        usage = _usage(data, "input_tokens", "output_tokens")
        if request.output_schema:
            for block in blocks:
                if block.get("type") == "tool_use" and block.get("name") == "respond":
                    return ModelResponse(block.get("input"), usage)
        return ModelResponse("".join(b["text"] for b in blocks if b.get("type") == "text"), usage)
