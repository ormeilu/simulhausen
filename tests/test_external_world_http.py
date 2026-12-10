import asyncio
import json
import os
from collections.abc import Callable, Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.request import urlopen
from uuid import uuid4

import httpx
import pytest
from pydantic import JsonValue

import simulhausen as sim
from simulhausen.harbor.judge import judge_transcript
from simulhausen.harbor.play import play_and_judge
from simulhausen.harbor.spec import ScenarioSpec
from simulhausen.harbor.transcript import read_transcript, write_play_outputs


@contextmanager
def _serve(request: Callable[[str, str, Any], Any]) -> Generator[str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self._respond(request("POST", self.path, payload))

        def do_GET(self) -> None:
            self._respond(request("GET", self.path, None))

        def _respond(self, data: Any) -> None:
            payload = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def inventory_world() -> sim.WorldRegistry:
    """Developer registration: allocate a distinct test-service namespace per attempt."""
    namespace = uuid4().hex
    url = f"{os.environ['TEST_INVENTORY_SERVICE']}/stock/{namespace}"

    async def set_stock(params: dict[str, JsonValue]) -> None:
        async with httpx.AsyncClient() as client:
            (await client.post(url, json=params)).raise_for_status()

    async def initialize(inputs: dict[str, JsonValue]) -> None:
        initial = inputs["inventory"]
        assert isinstance(initial, dict)
        await set_stock(initial)

    async def observe() -> JsonValue:
        async with httpx.AsyncClient() as client:
            return (await client.get(url)).raise_for_status().json()

    adapter = sim.openai_chat_adapter(
        os.environ["TEST_INVENTORY_AGENT"], model="stock-desk", extra_body={"fixture_id": namespace}
    )
    return sim.WorldRegistry(
        generators={"stock_fixture": lambda rng, params: params},
        initialize=initialize,
        mutations={"set_stock": set_stock},
        observations={"current_stock": observe},
        participants={"http_stock_desk": adapter},
    )


def idle_target() -> sim.AgentAdapter:
    return sim.function_adapter(lambda _: "Idle")


def _scenario(quantity: int) -> ScenarioSpec:
    target = {
        "type": "python",
        "factory": "test_external_world_http:idle_target",
        "world_factory": "test_external_world_http:inventory_world",
    }
    return ScenarioSpec.model_validate(
        {
            "id": "external-inventory",
            "name": "Read updated stock",
            "description": "Check the desk's stock before and after the fixture's inventory changes.",
            "target": target,
            "world": {"generate": {"inventory": {"name": "stock_fixture", "params": {"quantity": 7}}}},
            "participants": {"desk": {"type": "target", "registration": "http_stock_desk"}},
            "script": [
                {"capture": {"name": "before", "reader": "current_stock"}},
                {"send": {"sender": "user", "recipient": "desk", "content": "What is in stock?"}},
                {"reply": {"sender": "desk", "recipient": "user"}},
                {"mutate": {"name": "set_stock", "params": {"quantity": quantity}}},
                {"capture": {"name": "after", "reader": "current_stock"}},
                {"send": {"sender": "user", "recipient": "desk", "content": "How about now?"}},
                {"reply": {"sender": "desk", "recipient": "user"}},
            ],
            "checks": [
                {"type": "snapshot_equals", "snapshot": "before", "expected": {"quantity": 7}},
                {"type": "snapshot_equals", "snapshot": "after", "expected": {"quantity": quantity}},
                {"type": "reply_contains", "text": f"stock now: {quantity}"},
            ],
        }
    )


async def test_registered_world_mutates_an_external_service_used_by_http_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock: dict[str, dict[str, Any]] = {}
    seen: dict[str, list[Any]] = {}

    def inventory(method: str, path: str, body: Any) -> Any:
        if method == "POST":
            stock[path] = body
        return stock[path]

    async def attempt(spec: ScenarioSpec, output: Path) -> None:
        assert spec.target is not None
        verdict = await play_and_judge(spec, spec.target)
        assert verdict.status is sim.ScenarioStatus.PASS, verdict.result.failure_summary()
        assert verdict.transcript is not None
        write_play_outputs(output, verdict.transcript)

    specs = [_scenario(0), _scenario(4)]
    with _serve(inventory) as service:

        def agent(method: str, path: str, body: Any) -> Any:
            assert (method, path) == ("POST", "/v1/chat/completions")
            fixture = body["fixture_id"]
            with urlopen(f"{service}/stock/{fixture}", timeout=5) as response:
                quantity = json.load(response)["quantity"]
            seen.setdefault(fixture, []).append(quantity)
            return {"choices": [{"message": {"content": f"stock now: {quantity}"}}]}

        with _serve(agent) as endpoint:
            monkeypatch.setenv("TEST_INVENTORY_SERVICE", service)
            monkeypatch.setenv("TEST_INVENTORY_AGENT", f"{endpoint}/v1")
            await asyncio.gather(*(attempt(spec, tmp_path / str(index)) for index, spec in enumerate(specs)))

    assert len(seen) == 2
    assert {values[1] for values in seen.values()} == {0, 4}
    assert all(values[0] == 7 and len(values) == 2 for values in seen.values())

    for index, spec in enumerate(specs):
        transcript = read_transcript(tmp_path / str(index) / "transcript.json")
        assert transcript.generated_inputs == {"inventory": {"quantity": 7}}
        assert transcript.messages[-1].content == f"stock now: {0 if index == 0 else 4}"
        regrade = await judge_transcript(spec, transcript)
        assert regrade.status is sim.ScenarioStatus.PASS
