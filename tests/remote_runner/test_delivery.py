from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
import sys
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from simulhausen.remote_runner import ExecutionResult, PullRunner, RunnerConfig
from simulhausen.remote_runner.client import AdminClient, AdminProtocolError, AdminUnavailable
from simulhausen.remote_runner.execution import ScenarioExecutor
from simulhausen.remote_runner.registry import EnvironmentRegistry, Suite
from simulhausen.remote_runner.store import DurableStore, SpoolBusy


def _config(directory: Path, url: str = "http://localhost:1") -> RunnerConfig:
    return RunnerConfig(url, uuid4().hex, directory / "spool", "ci", poll_interval=0.01)


def _claim() -> dict[str, Any]:
    identity = str(uuid4())
    return {
        "job_id": identity,
        "attempt_id": identity,
        "scenario_id": "test",
        "format": "json",
        "scenario_text": "{}",
        "scenario_sha256": hashlib.sha256(b"{}").hexdigest(),
        "environment": "ci",
    }


def test_private_spool_refuses_another_process_and_recovers_after_owner_dies(tmp_path: Path) -> None:
    claim = _claim()
    (tmp_path / "claim.json").write_text(json.dumps(claim))
    source = """
import asyncio, json, pathlib, sys
from simulhausen.remote_runner import PullRunner, RunnerConfig

root = pathlib.Path(sys.argv[1])
class Execute:
    async def execute(self, job, context):
        with (root / "starts").open("a") as out:
            out.write("entered\\n")
        await asyncio.Event().wait()

runner = PullRunner(RunnerConfig("http://localhost:1", "unused", root / "spool", "ci"), executor=Execute())
asyncio.run(runner.deliver_job(json.loads((root / "claim.json").read_text())))
"""
    process = subprocess.Popen([sys.executable, "-c", source, str(tmp_path)])
    try:
        until = time.monotonic() + 30
        while not (tmp_path / "starts").exists():
            assert process.poll() is None and time.monotonic() < until
            time.sleep(0.02)
        reader = PullRunner(_config(tmp_path))
        try:
            with pytest.raises(SpoolBusy):
                asyncio.run(reader.run_once())
            assert reader.pending_finish(claim["job_id"]) is None
            assert asyncio.run(reader.deliver_job(claim)).status == "unverified"
        finally:
            reader.close()
    finally:
        process.kill()
        process.wait(timeout=10)
    restored = PullRunner(_config(tmp_path))
    try:
        result = asyncio.run(restored.deliver_job(claim))
        assert result.status == "unverified" and "not replayed" in (result.reason or "")
        assert (tmp_path / "starts").read_text().splitlines() == ["entered"]
    finally:
        restored.close()


@pytest.mark.asyncio
async def test_loss_of_finish_reply_after_commit_resends_identical_body(tmp_path: Path) -> None:
    claim = _claim()
    finishes: list[bytes] = []
    requests: list[str] = []
    calls = 0

    class Executor:
        async def execute(self, job, context):
            nonlocal calls
            calls += 1
            context.emit("sdk", {"index": calls})
            return ExecutionResult("pass", metadata={"count": calls})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_PUT(self):
            self.do_POST()

        def do_POST(self):
            requests.append(self.path)
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path.endswith("/finish"):
                finishes.append(body)
                if len(finishes) == 1:
                    self.close_connection = True
                    return
            if self.path.endswith("/claim") and requests.count(self.path) == 1:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(claim).encode())
                return
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        config = _config(tmp_path, f"http://127.0.0.1:{server.server_port}")
        try:
            for index in range(2):
                worker = PullRunner(config, executor=Executor())
                try:
                    outcome = await worker.run_once()
                    assert worker.pending_deliveries() == ([claim["job_id"]] if index == 0 else [])
                    assert (outcome is None) == (index == 1)
                finally:
                    worker.close()
        finally:
            server.shutdown()
            thread.join()
    assert len(finishes) == 2 and finishes[0] == finishes[1] and calls == 1
    assert [path.rsplit("/", 1)[-1] for path in requests][-3:] == ["finish", "finish", "claim"]


def test_event_batch_bounds_wire_bytes_preserves_sdk_offsets_and_retains_oversized_row(tmp_path: Path) -> None:
    store = DurableStore(tmp_path)
    try:
        for index in range(30):
            store.emit("job", "sdk", {"offset": 99, "sequence": index, "non_ascii": "🐍" * 8})
        seen = []
        while True:
            offset, events = store.event_batch("job", "sdk", 7, 400)
            if not events:
                break
            assert offset == len(seen) and len(events) <= 7
            assert len(json.dumps({"stream_id": "sdk", "offset": offset, "events": events}).encode()) <= 400
            assert all(event["offset"] == 99 for event in events)
            seen.extend(e["sequence"] for e in events)
            store.mark_events("job", "sdk", offset + len(events) - 1)
        assert seen == list(range(30))
        store.emit("job", "sdk", {"payload": "x" * 401})
        with pytest.raises(ValueError, match="offset 30"):
            store.event_batch("job", "sdk", 7, 400)
        assert len(store.events("job", "sdk", pending_only=True)) == 1
    finally:
        store.close()


@pytest.mark.asyncio
async def test_continuous_worker_retries_same_claim_and_releases_lock_on_shutdown(tmp_path, monkeypatch):
    claim = _claim()
    claim_ids = []
    finished = asyncio.Event()
    calls = 0

    class Executor:
        async def execute(self, job, context):
            nonlocal calls
            calls += 1
            return ExecutionResult("pass")

    class Client(AdminClient):
        async def heartbeat(self):
            raise AdminUnavailable("temporary outage")

        async def claim(self, request_id):
            claim_ids.append(request_id)
            if len(claim_ids) <= 2:
                raise AdminUnavailable("temporary outage")
            return claim if len(claim_ids) == 3 else None

        async def artifact(self, job_id, name, content):
            pass

        async def finish(self, job_id, payload):
            finished.set()

    monkeypatch.setattr("simulhausen.remote_runner.runner.AdminClient", Client)
    worker = PullRunner(_config(tmp_path), executor=Executor())
    task = asyncio.create_task(worker.run_forever())
    try:
        await asyncio.wait_for(finished.wait(), 10)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert len(set(claim_ids[:3])) == 1 and calls == 1
    with worker.store.worker_lock():
        assert worker.pending_deliveries() == []
    worker.close()


@pytest.mark.parametrize("exit_code", [0, 1, 2, 3, 4, 5])
@pytest.mark.asyncio
async def test_pytest_subprocess_exit_and_environment(tmp_path, monkeypatch, exit_code):
    cfg = _config(tmp_path)
    monkeypatch.setenv("ALT_RUNNER_AUTH", cfg.token)
    monkeypatch.setenv("EXPLICIT_ALIAS", cfg.token)
    monkeypatch.setenv("SIMULHAUSEN_RUNNER_TOKEN", "another-sensitive-value")
    monkeypatch.setenv("EXPLICIT_OK", "allowed")
    monkeypatch.setenv("UNLISTED", "private")
    script = tmp_path / "suite.py"
    script.write_text("""
import json, os, sys
from pathlib import Path
from argparse import ArgumentParser
p = ArgumentParser()
p.add_argument("--sim-report", type=Path)
opts, _ = p.parse_known_args()
assert os.getenv("EXPLICIT_OK") == "allowed"
assert not ({"ALT_RUNNER_AUTH", "EXPLICIT_ALIAS", "SIMULHAUSEN_RUNNER_TOKEN", "UNLISTED"} & os.environ.keys())
opts.sim_report.write_text(json.dumps({"scenarios": []}))
sys.exit(int(sys.argv[1]))
""")
    claim = _claim()
    claim["manifest"] = {"suite": "suite"}
    suite = Suite(
        (sys.executable, str(script), str(exit_code)),
        tmp_path,
        ("EXPLICIT_ALIAS", "ALT_RUNNER_AUTH", "EXPLICIT_OK", "SIMULHAUSEN_RUNNER_TOKEN"),
    )
    registry = EnvironmentRegistry("ci", "local", tmp_path, suites={"suite": suite})
    runner = PullRunner(cfg, executor=ScenarioExecutor(registry, sensitive_env=("ALT_RUNNER_AUTH",)))
    try:
        outcome = await runner.deliver_job(claim)
        assert outcome.status == ("pass" if exit_code == 0 else "fail" if exit_code == 1 else "unverified")
        assert runner.pending_artifact(claim["job_id"], "pytest-output.txt") == b""
    finally:
        runner.close()


@pytest.mark.parametrize(
    "settings",
    [
        {"poll_interval": 0},
        {"request_timeout": float("inf")},
        {"event_batch_size": 501},
        {"event_batch_bytes": 4 * 1024 * 1024 + 1},
        {"url": "file:///tmp/other"},
    ],
)
def test_config_rejects_invalid_delivery_bounds(tmp_path, settings):
    with pytest.raises(ValueError):
        replace(_config(tmp_path), **settings)


@pytest.mark.asyncio
async def test_permanent_delivery_error_retains_spool_and_prevents_next_claim(tmp_path, monkeypatch):
    claim = _claim()
    config = _config(tmp_path)
    worker = PullRunner(config)
    await worker.deliver_job(claim)
    calls = []

    class Denied(AdminClient):
        async def artifact(self, job_id, name, content):
            raise AdminProtocolError("403")

        async def claim(self, request_id):
            calls.append(request_id)

    monkeypatch.setattr("simulhausen.remote_runner.runner.AdminClient", Denied)
    try:
        with pytest.raises(AdminProtocolError, match="403"):
            await worker.run_once()
        assert worker.pending_deliveries() == [claim["job_id"]]
        assert worker.pending_artifact(claim["job_id"], "scenario.json") == b"{}"
        assert not calls
    finally:
        worker.close()


@pytest.mark.asyncio
async def test_redirect_is_never_followed_and_http_response_body_is_not_logged(tmp_path: Path) -> None:
    received = []
    statuses = iter([302, 429, 422])
    private_body = uuid4().hex

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            received.append(self.path)
            self.send_response(next(statuses))
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            self.wfile.write(private_body.encode())

        def do_GET(self):
            received.append(self.path)
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        config = _config(tmp_path, f"http://127.0.0.1:{server.server_port}")
        client = AdminClient(config)
        try:
            for status, error in [(302, AdminProtocolError), (429, AdminUnavailable), (422, AdminProtocolError)]:
                with pytest.raises(error, match=str(status)) as failure:
                    await client.heartbeat()
                assert private_body not in str(failure.value)
                assert config.token not in str(failure.value)
            assert received == ["/api/runner/heartbeat"] * 3
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.asyncio
async def test_live_flush_cannot_finish_a_newly_completed_attempt_before_its_last_stream(tmp_path):
    runner = PullRunner(_config(tmp_path))
    claim = _claim()
    job = runner.store.add_job(claim)
    runner.store.emit(job.job_id, "early", {"n": 1})
    delivered = []

    class Client(AdminClient):
        async def events(self, job_id, stream_id, offset, events):
            delivered.append(stream_id)
            if stream_id == "early":
                runner.store.emit(job_id, "late", {"n": 2})
                runner.store.finish(job_id, ExecutionResult("pass"))

        async def finish(self, job_id, payload):
            delivered.append("finish")

    client = Client(runner.config)
    try:
        await runner.flush(client, job.job_id)
        assert delivered == ["early"]
        assert runner.pending_finish(job.job_id)
        await runner.flush(client, job.job_id)
        assert delivered == ["early", "late", "finish"]
    finally:
        runner.close()
