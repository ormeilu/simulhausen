from __future__ import annotations

import asyncio
import json
from http.client import HTTPException
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

if TYPE_CHECKING:
    from simulhausen.remote_runner.models import RunnerConfig


class AdminProtocolError(RuntimeError):
    pass


class AdminUnavailable(ConnectionError):
    """Retry the same request after transport failure or transient HTTP status."""


class _NoRedirect(HTTPRedirectHandler):
    # The runner has one admin endpoint. Never forward its bearer to a redirect target.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class AdminClient:
    def __init__(self, config: RunnerConfig) -> None:
        self.base_url = config.url.rstrip("/") + "/api/runner"
        self.token = config.token
        self.timeout = config.request_timeout
        self.opener = build_opener(_NoRedirect())

    async def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None, content: bytes | None = None
    ) -> tuple[int, bytes]:
        body = content if content is not None else json.dumps(payload).encode() if payload is not None else None
        request = Request(
            self.base_url + path,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                **({"Content-Type": "application/json"} if content is None and body is not None else {}),
                **({"Content-Type": "application/octet-stream"} if content is not None else {}),
            },
        )

        def call() -> tuple[int, bytes]:
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    return response.status, response.read()
            except HTTPError as exc:
                exc.close()
                if exc.code in (408, 425, 429) or 500 <= exc.code < 600:
                    raise AdminUnavailable(f"temporary admin HTTP {exc.code} for {method} {path}") from None
                raise AdminProtocolError(f"admin HTTP {exc.code} for {method} {path}") from None
            except (HTTPException, OSError) as exc:
                raise AdminUnavailable(f"admin transport failure ({type(exc).__name__}) for {method} {path}") from None

        return await asyncio.to_thread(call)

    async def claim(self, request_id: str) -> dict[str, Any] | None:
        status, body = await self._request("POST", "/claim", {"request_id": request_id})
        if status == 204:
            return None
        if status != 200:
            raise AdminProtocolError(f"claim returned unexpected status {status}")
        try:
            value = json.loads(body)
        except (ValueError, UnicodeError):
            raise AdminProtocolError("claim did not return valid JSON") from None
        if not isinstance(value, dict):
            raise AdminProtocolError("claim did not return an object")
        return value

    async def _ack(
        self, method: str, path: str, payload: dict[str, Any] | None = None, content: bytes | None = None
    ) -> None:
        status, _ = await self._request(method, path, payload, content)
        if status != 204:
            raise AdminProtocolError(f"unexpected HTTP {status} for {method} {path}; expected 204")

    async def heartbeat(self) -> None:
        await self._ack("POST", "/heartbeat", {})

    async def events(self, job_id: str, stream_id: str, offset: int, events: list[dict[str, Any]]) -> None:
        await self._ack(
            "POST",
            f"/jobs/{quote(job_id, safe='')}/events",
            {"stream_id": stream_id, "offset": offset, "events": events},
        )

    async def artifact(self, job_id: str, name: str, content: bytes) -> None:
        await self._ack("PUT", f"/jobs/{quote(job_id, safe='')}/artifacts/{quote(name, safe='')}", content=content)

    async def finish(self, job_id: str, payload: dict[str, Any]) -> None:
        await self._ack("POST", f"/jobs/{quote(job_id, safe='')}/finish", payload)

    async def input_artifact(self, job_id: str, name: str) -> bytes:
        status, body = await self._request("GET", f"/jobs/{quote(job_id, safe='')}/inputs/{quote(name, safe='')}")
        if status != 200:
            raise AdminProtocolError(f"input artifact returned unexpected status {status}")
        return body
