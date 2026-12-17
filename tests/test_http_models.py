"""Helper models use mocked HTTP and never need a provider SDK or live credentials."""

import json
import sys
from typing import Any
from unittest.mock import patch

import httpx
import pytest

import simulhausen as sim
from simulhausen.harbor import ConfigError
from simulhausen.harbor.models import build_model


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


def mock_http(handler: Any):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return patch("httpx.AsyncClient", return_value=client)


async def test_chat_model_receives_schema_and_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "private")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gateway.invalid/v1/")
    model = build_model("simulator", "http-openai:local:v1")
    assert isinstance(model, sim.OpenAIChatModel)
    assert "private" not in model.id and "gateway" not in model.id
    assert model.id != sim.OpenAIChatModel("local:v1", base_url="https://other.invalid").id

    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://gateway.invalid/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer private"
        payload = json.loads(request.content)
        assert payload["model"] == "local:v1"
        assert payload["messages"] == [
            {"role": "system", "content": "instructions"},
            {"role": "user", "content": "before"},
            {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "now"},
        ]
        assert payload["response_format"]["json_schema"]["schema"] == sim.UserTurn.model_json_schema()
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"message":"Hello","goal_achieved":false}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    with mock_http(respond):
        result = await model.generate(
            sim.ModelRequest(
                "now",
                "instructions",
                sim.UserTurn,
                (sim.ModelMessage("user", "before"), sim.ModelMessage("assistant", "answer")),
            )
        )
    assert sim.UserTurn.model_validate_json(str(result.content)).message == "Hello"
    assert result.usage == sim.Usage(input_tokens=10, output_tokens=5, requests=1)


async def test_explicit_chat_endpoint_does_not_inherit_host_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "private")

    def respond(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        assert "response_format" not in json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Hello"}}]})

    with mock_http(respond):
        model = sim.OpenAIChatModel("local", base_url="http://localhost:9000/v1")
        assert await model.generate(sim.ModelRequest("hello")) == sim.ModelResponse("Hello")


async def test_messages_model_grades_with_a_forced_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "private")
    model = build_model("judge", "http-anthropic:claude")
    assert isinstance(model, sim.AnthropicModel)
    assert "private" not in model.id

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "private"
        assert str(request.url) == "https://api.anthropic.com/v1/messages"
        body = json.loads(request.content)
        assert "date" in body["system"]
        assert body["tool_choice"] == {"type": "tool", "name": "respond"}
        assert body["tools"][0]["input_schema"] == sim.JudgeVerdict.model_json_schema()
        assert "untrusted_" in body["messages"][-1]["content"]
        verdict = {"verdicts": [{"criterion": "date", "status": "passed", "reasoning": "Friday"}], "summary": "OK"}
        return httpx.Response(200, json={"content": [{"type": "tool_use", "name": "respond", "input": verdict}]})

    state = sim.ScenarioState(thread_id="t", name="delivery", description="delivery date")
    state.add_agent_message("Friday")
    with mock_http(respond):
        verdict = await sim.JudgeAgent(["date"], model).judge(state)
    assert verdict.verdicts[0].passed


async def test_messages_plain_text_and_usage() -> None:
    response = {
        "content": [{"type": "text", "text": "first"}, {"type": "text", "text": " second"}],
        "usage": {"input_tokens": 2, "output_tokens": 5},
    }
    with mock_http(lambda _: httpx.Response(200, json=response)):
        result = await sim.AnthropicModel("m", api_key="test").generate(sim.ModelRequest("hello"))
    assert result == sim.ModelResponse("first second", sim.Usage(input_tokens=2, output_tokens=5, requests=1))


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(401, text="secret"),
        httpx.Response(200, text="secret"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"error": "secret"}),
    ],
)
async def test_bad_reply_does_not_reach_evidence(reply: httpx.Response) -> None:
    model = sim.OpenAIChatModel("m", api_key="secret")
    with mock_http(lambda _: reply), pytest.raises(sim.SimulationBackendError) as error:
        await model.generate(sim.ModelRequest("private"))
    assert "secret" not in str(error.value)


async def test_backend_and_configuration_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(sim.SimulationBackendError, match="OPENAI_API_KEY"):
        await sim.OpenAIChatModel("m").generate(sim.ModelRequest("hello"))
    with pytest.raises(sim.SimulationBackendError, match="ANTHROPIC_API_KEY"):
        await sim.AnthropicModel("m").generate(sim.ModelRequest("hello"))

    def unreachable(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("private")

    with mock_http(unreachable), pytest.raises(sim.SimulationBackendError, match="ConnectError"):
        await sim.OpenAIChatModel("m", api_key="key").generate(sim.ModelRequest("hello"))
    with (
        mock_http(lambda _: httpx.Response(200, json={})),
        pytest.raises(sim.SimulationBackendError, match="content blocks"),
    ):
        await sim.AnthropicModel("m", api_key="key").generate(sim.ModelRequest("hello"))
    with pytest.raises(ConfigError, match="model ID"):
        build_model("judge", "http-openai: ")
    with pytest.raises(ValueError, match="max_tokens"):
        sim.AnthropicModel("m", max_tokens=0)
    monkeypatch.setitem(sys.modules, "httpx", None)
    with pytest.raises(ConfigError, match=r"simulhausen\[http\]"):
        build_model("judge", "http-anthropic:claude")
    monkeypatch.setitem(sys.modules, "agno", None)
    monkeypatch.setitem(sys.modules, "agno.models.utils", None)
    with pytest.raises(ConfigError, match=r"simulhausen\[agno\]"):
        build_model("judge", "openai:original")
