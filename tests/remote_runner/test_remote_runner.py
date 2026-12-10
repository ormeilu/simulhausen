from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from simulhausen.harbor.spec import ScenarioSpec
from simulhausen.remote_runner import ExecutionResult, PullRunner, RunnerConfig
from simulhausen.remote_runner.__main__ import main
from simulhausen.remote_runner.execution import ScenarioExecutor
from simulhausen.remote_runner.models import ClaimedJob
from simulhausen.remote_runner.registry import EnvironmentRegistry

EXAMPLES = Path("examples").resolve()
REFUND_SCENARIO = (EXAMPLES / "refund-once.toml").read_text()


class Claim:
    def __init__(self) -> None:
        self.job_id = "11111111-1111-1111-1111-111111111111"
        self.scenario_id = "refund-once"
        self.scenario_text = json.dumps(
            {
                "id": "refund-once",
                "name": "Refund once",
                "description": "Ask twice",
                "target": {"type": "registered", "name": "refund"},
                "checks": [],
            }
        )
        self.format = "json"
        self.environment = "test"
        self.operation = "execute"
        self.attempt_id = self.job_id
        self.run_id = "run-1"
        self.project_id = "project-1"
        self.revision = 7
        self.scenario_sha256 = hashlib.sha256(self.scenario_text.encode()).hexdigest()
        self.manifest = {}

    def set_scenario(self, text: str, format: str = "json") -> None:
        self.scenario_text = text
        self.format = format
        self.scenario_sha256 = hashlib.sha256(text.encode()).hexdigest()


class OfflineExecutor:
    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, job, context):
        self.calls += 1
        context.emit("sdk", {"sequence": 1})
        context.emit("sdk", {"sequence": 2})
        context.artifact("transcript.json", b'{"messages": []}')
        return ExecutionResult(status="pass")


def test_comparison_metadata_records_effective_judge_and_grading_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    job = ClaimedJob(vars(Claim()))
    declaration = {
        "id": "refund-once",
        "name": "Refund once",
        "description": "Ask twice",
        "criteria": ["One refund"],
        "judge_model": "openai:declared",
        "additional_context": "The first refund succeeded",
        "script": [{"agent": "Refund succeeded"}, {"judge": {"criteria": ["Answer was accurate"]}}],
    }
    spec = ScenarioSpec.model_validate(declaration)
    monkeypatch.setenv("SIMULHAUSEN_JUDGE_MODEL", "openai:effective-a")
    original_model = ScenarioExecutor._effective_judge_model(spec)
    monkeypatch.setenv("SIMULHAUSEN_JUDGE_MODEL", "openai:effective-b")
    original = ScenarioExecutor._comparison_metadata(spec, job, effective_model=original_model)
    rerun = ScenarioExecutor._comparison_metadata(
        spec, job, effective_model=ScenarioExecutor._effective_judge_model(spec)
    )
    assert original["provenance_version"] == 1
    assert original["judge"]["effective_model"] == "openai:effective-a"
    assert rerun["judge"]["effective_model"] == "openai:effective-b"
    assert rerun["grading_settings_sha256"] == original["grading_settings_sha256"]
    assert "effective_model" not in ScenarioExecutor._comparison_metadata(spec, job)["judge"]

    different_settings = [
        {"additional_context": "The first refund was declined"},
        {"script": [{"agent": "Refund succeeded"}, {"judge": {"criteria": ["Answer cited evidence"]}}]},
        {"script": [{"agent": "Refund succeeded"}, {"judge": {"additional_context": "Use the ledger"}}]},
    ]
    for update in different_settings:
        changed = ScenarioExecutor._comparison_metadata(ScenarioSpec.model_validate(declaration | update), job)
        assert changed["grading_settings_sha256"] != original["grading_settings_sha256"]


def config(tmp_path: Path) -> RunnerConfig:
    return RunnerConfig(
        url="http://admin.invalid",
        token="secret",
        state_dir=tmp_path / "state",
        environment="test",
    )


@pytest.mark.asyncio
async def test_reconnect_delivers_buffered_attempt_without_replaying_target(tmp_path: Path) -> None:
    executor = OfflineExecutor()
    runner = PullRunner(config(tmp_path), executor=executor)

    claim = Claim()
    delivered = await runner.deliver_job(vars(claim))

    assert delivered.status == "pass"
    assert executor.calls == 1

    restored = PullRunner(config(tmp_path), executor=executor)
    pending = restored.pending_deliveries()

    assert pending == [claim.job_id]
    assert [event["offset"] for event in restored.pending_events(claim.job_id, "sdk")] == [0, 1]
    assert restored.pending_artifact(claim.job_id, "transcript.json") == b'{"messages": []}'
    assert restored.pending_finish(claim.job_id) == {"status": "pass", "reason": None, "metadata": {}}


class AdminServer:
    def __init__(self, claim: Claim) -> None:
        self.claim = claim
        self.requests: list[tuple[str, str]] = []
        self.event_batches: list[dict] = []
        self.artifacts: dict[str, bytes] = {}
        self.finishes: list[dict] = []
        self.fail_events = 0
        self.fail_finishes = 0
        self.max_events = 500
        self.claimed_request_id: str | None = None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args) -> None:
                pass

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length", 0)))

            def _send(self, status: int, payload: dict | None = None) -> None:
                body = b"" if payload is None else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                server.requests.append(("POST", self.path))
                body = self._body()
                if self.path == "/api/runner/claim":
                    request = json.loads(body)
                    server.requests.append(("request_id", request["request_id"]))
                    if server.claimed_request_id is None or server.claimed_request_id == request["request_id"]:
                        server.claimed_request_id = request["request_id"]
                        self._send(200, vars(server.claim))
                    else:
                        self._send(204)
                elif self.path == "/api/runner/heartbeat":
                    self._send(204)
                elif self.path.endswith("/events"):
                    if len(json.loads(body)["events"]) > server.max_events:
                        self._send(422)
                        return
                    if server.fail_events:
                        server.fail_events -= 1
                        self._send(503, {"error": "offline"})
                        return
                    server.event_batches.append(json.loads(body))
                    self._send(204)
                elif self.path.endswith("/finish"):
                    if server.fail_finishes:
                        server.fail_finishes -= 1
                        self._send(503)
                        return
                    server.finishes.append(json.loads(body))
                    self._send(204)
                else:
                    self._send(404)

            def do_PUT(self) -> None:
                server.requests.append(("PUT", self.path))
                server.artifacts[self.path.rsplit("/", 1)[-1]] = self._body()
                self._send(204)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()


@pytest.mark.asyncio
async def test_http_disconnect_replays_events_artifacts_and_finish_once(tmp_path: Path) -> None:
    claim = Claim()
    admin = AdminServer(claim)
    executor = OfflineExecutor()
    settings = RunnerConfig(admin.url, "secret", tmp_path / "state", "test", poll_interval=0.01)
    try:
        admin.fail_events = 1
        runner = PullRunner(settings, executor=executor)
        outcome = await runner.run_once()
        assert outcome is not None
        assert outcome.status == "pass"
        assert len(admin.event_batches) == 0
        assert admin.artifacts == {}

        admin.fail_events = 0
        restored = PullRunner(settings, executor=executor)
        assert (await restored.run_once()) is None
        assert restored.pending_deliveries() == []
        assert admin.artifacts["scenario.json"] == claim.scenario_text.encode()
    finally:
        admin.close()

    assert executor.calls == 1
    assert [batch["offset"] for batch in admin.event_batches] == [0]
    assert admin.event_batches[0]["stream_id"] == "sdk"
    assert [event["sequence"] for event in admin.event_batches[0]["events"]] == [1, 2]
    assert admin.finishes == [{"status": "pass", "reason": None, "metadata": {}}]


@pytest.mark.asyncio
async def test_events_reach_admin_while_attempt_is_running(tmp_path: Path) -> None:
    class WaitingExecutor(OfflineExecutor):
        async def execute(self, job, context):
            self.calls += 1
            context.emit("sdk", {"sequence": 1})
            for _ in range(100):
                if admin.event_batches:
                    return ExecutionResult(status="pass")
                await __import__("asyncio").sleep(0.01)
            raise AssertionError("event was not delivered live")

    claim = Claim()
    admin = AdminServer(claim)
    try:
        runner = PullRunner(RunnerConfig(admin.url, "secret", tmp_path / "state", "test", poll_interval=0.01))
        runner.executor = WaitingExecutor()
        outcome = await runner.run_once()
        assert outcome is not None
        assert outcome.status == "pass"
    finally:
        admin.close()


@pytest.mark.asyncio
async def test_restart_finishes_interrupted_claim_unverified_without_executing(tmp_path: Path) -> None:
    claim = Claim()
    executor = OfflineExecutor()
    interrupted = PullRunner(config(tmp_path), executor=executor)
    interrupted.store.add_job(vars(claim))
    interrupted.close()

    restored = PullRunner(config(tmp_path), executor=executor)
    restored._recover_interrupted()

    assert executor.calls == 0
    finish = restored.pending_finish(claim.job_id)
    assert finish is not None
    assert finish["status"] == "unverified"
    assert "not replayed" in finish["reason"]


@pytest.mark.asyncio
async def test_registered_local_refund_scenario_saves_original_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLES))
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(
        """
[environments.test]
backend = "local"
[environments.test.targets.refund]
type = "python"
factory = "refund_agent:refund_target"
scripted = true
"""
    )
    scenario = REFUND_SCENARIO.replace(
        'target = { type = "python", factory = "refund_agent:refund_target", scripted = true }',
        'target = { type = "registered", name = "refund" }',
    )
    claim_data = Claim()
    claim_data.set_scenario(scenario, "toml")
    claim = vars(claim_data)
    registry = EnvironmentRegistry.from_file(registry_path, "test")
    runner = PullRunner(config(tmp_path), executor=ScenarioExecutor(registry))

    result = await runner.deliver_job(claim)

    assert result.status == "pass", result.reason
    artifacts = dict(runner.store.artifacts(claim["job_id"]))
    transcript = json.loads(artifacts["transcript.json"])
    assert len(transcript["messages"]) == 4
    snapshots = json.loads(artifacts["snapshots.json"])
    assert snapshots[-1]["value"] == [{"order": "1042", "cents": 4900}]
    manifest = json.loads(artifacts["manifest.json"])
    assert manifest["resolution"]["name"] == "refund"
    assert manifest["resolution"]["sha256"]
    assert runner.store.stream_ids(claim["job_id"])


@pytest.mark.asyncio
async def test_scenario_cannot_choose_an_arbitrary_python_factory(tmp_path: Path) -> None:
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text('[environments.test]\nbackend = "local"\n')
    claim_data = Claim()
    claim_data.set_scenario(
        json.dumps(
            {
                "id": "refund-once",
                "name": "Refund once",
                "description": "Ask twice",
                "target": {"type": "python", "factory": "os.system:system"},
                "checks": [{"type": "reply_contains", "text": "x"}],
            }
        )
    )
    claim = vars(claim_data)
    runner = PullRunner(
        config(tmp_path), executor=ScenarioExecutor(EnvironmentRegistry.from_file(registry_path, "test"))
    )

    result = await runner.deliver_job(claim)

    assert result.status == "unverified"
    assert result.reason is not None and "registered" in result.reason


@pytest.mark.asyncio
async def test_regrade_uses_saved_evidence_and_keeps_independent_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLES))
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(
        '[environments.test]\nbackend = "local"\n'
        '[environments.test.targets.refund]\ntype = "python"\n'
        'factory = "refund_agent:refund_target"\nscripted = true\n'
    )
    registry = EnvironmentRegistry.from_file(registry_path, "test")
    source_data = Claim()
    source_data.set_scenario(
        REFUND_SCENARIO.replace(
            'target = { type = "python", factory = "refund_agent:refund_target", scripted = true }',
            'target = { type = "registered", name = "refund" }',
        ),
        "toml",
    )
    source_claim = vars(source_data)
    source_runner = PullRunner(config(tmp_path), executor=ScenarioExecutor(registry))
    assert (await source_runner.deliver_job(source_claim)).status == "pass"
    artifacts = dict(source_runner.store.artifacts(source_claim["job_id"]))

    class Inputs:
        async def input_artifact(self, job_id, name):
            return artifacts[name]

    regrade_claim = vars(Claim())
    regrade_claim.update(
        job_id="22222222-2222-2222-2222-222222222222",
        attempt_id="22222222-2222-2222-2222-222222222222",
        operation="regrade",
        source_job_id=source_claim["job_id"],
        scenario_text=source_claim["scenario_text"],
        scenario_sha256=source_claim["scenario_sha256"],
        format="toml",
    )
    harbor_registry = EnvironmentRegistry("test", "harbor", tmp_path)
    regrade = PullRunner(config(tmp_path), executor=ScenarioExecutor(harbor_registry, Inputs()))

    regrade_result = await regrade.deliver_job(regrade_claim)
    assert regrade_result.status == "pass", regrade_result.reason
    regrade_artifacts = dict(regrade.store.artifacts(regrade_claim["job_id"]))
    result = json.loads(regrade_artifacts["result.json"])
    assert result["record"]["attempt_id"] == regrade_claim["job_id"]
    assert result["attempt_id"] == regrade_claim["job_id"]
    assert regrade_artifacts["source-transcript.json"] == artifacts["transcript.json"]
    assert regrade_artifacts["source-manifest.json"] == artifacts["manifest.json"]
    assert json.loads(regrade_artifacts["manifest.json"])["source_job_id"] == source_claim["job_id"]


@pytest.mark.asyncio
async def test_repeat_compares_actual_initial_rows_and_new_attempt_starts_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLES))
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(
        '[environments.test]\nbackend = "local"\n'
        '[environments.test.targets.refund]\ntype = "python"\n'
        'factory = "refund_agent:refund_target"\nscripted = true\n'
        'repeat_contract = "fresh-refund-ledger/v1"\nrepeat_initial_snapshot = "initial"\n'
        'repeat_initial_reader = "refund_transactions"\n'
    )
    registry = EnvironmentRegistry.from_file(registry_path, "test")
    source_data = Claim()
    source_data.set_scenario(
        REFUND_SCENARIO.replace(
            'target = { type = "python", factory = "refund_agent:refund_target", scripted = true }',
            'target = { type = "registered", name = "refund" }',
        ),
        "toml",
    )
    source_claim = vars(source_data)
    source_runner = PullRunner(config(tmp_path), executor=ScenarioExecutor(registry))
    source_result = await source_runner.deliver_job(source_claim)
    artifacts = dict(source_runner.store.artifacts(source_claim["job_id"]))

    class Inputs:
        async def input_artifact(self, job_id, name):
            return artifacts[name]

    repeat_claim = vars(Claim())
    repeat_claim.update(
        job_id="44444444-4444-4444-4444-444444444444",
        attempt_id="44444444-4444-4444-4444-444444444444",
        operation="repeat",
        source_job_id=source_claim["job_id"],
        scenario_text=source_claim["scenario_text"],
        scenario_sha256=source_claim["scenario_sha256"],
        format="toml",
    )
    repeat = PullRunner(config(tmp_path), executor=ScenarioExecutor(registry, Inputs()))
    repeated = await repeat.deliver_job(repeat_claim)

    assert source_result.status == "pass"
    assert repeated.status == "pass", repeated.reason
    assert repeated.metadata["repeat_verified"] is True
    assert repeated.metadata["initial_world"]["sha256"] == source_result.metadata["initial_world"]["sha256"]
    repeated_snapshots = json.loads(dict(repeat.store.artifacts(repeat_claim["job_id"]))["snapshots.json"])
    source_snapshots = json.loads(artifacts["snapshots.json"])
    assert repeated_snapshots[0]["value"] == source_snapshots[0]["value"] == []
    assert repeated_snapshots[-1]["value"] == source_snapshots[-1]["value"]

    fresh_claim = vars(Claim())
    fresh_claim.update(
        job_id="55555555-5555-5555-5555-555555555555",
        attempt_id="55555555-5555-5555-5555-555555555555",
        scenario_text=source_claim["scenario_text"],
        scenario_sha256=source_claim["scenario_sha256"],
        format="toml",
    )
    fresh = PullRunner(config(tmp_path), executor=ScenarioExecutor(registry))
    fresh_result = await fresh.deliver_job(fresh_claim)
    fresh_snapshots = json.loads(dict(fresh.store.artifacts(fresh_claim["job_id"]))["snapshots.json"])
    assert fresh_result.status == "pass"
    assert fresh_snapshots[0]["value"] == []


def test_module_entry_point_flushes_and_claims_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = AdminServer(Claim())
    admin.claimed_request_id = "already-claimed"
    config_path = tmp_path / "runner.toml"
    config_path.write_text(
        f"""
[runner]
url = {json.dumps(admin.url)}
token_env = "TEST_RUNNER_TOKEN"
environment = "test"
state_dir = "state"
[environments.test]
backend = "local"
"""
    )
    monkeypatch.setenv("TEST_RUNNER_TOKEN", "test-token")
    try:
        assert main(["--config", str(config_path), "--once"]) == 0
    finally:
        admin.close()
    assert ("POST", "/api/runner/claim") in admin.requests


@pytest.mark.asyncio
async def test_large_backlog_replays_in_bounded_batches(tmp_path: Path) -> None:
    class LargeExecutor(OfflineExecutor):
        async def execute(self, job, context):
            self.calls += 1
            for index in range(1005):
                context.emit("sdk", {"sequence": index, "payload": "x" * 1000})
            return ExecutionResult(status="pass", metadata={"repeatable": False})

    admin = AdminServer(Claim())
    try:
        runner = PullRunner(RunnerConfig(admin.url, "secret", tmp_path / "state", "test", poll_interval=0.01))
        runner.executor = LargeExecutor()
        result = await runner.run_once()
        assert result is not None and result.status == "pass"
    finally:
        admin.close()
    assert sum(len(batch["events"]) for batch in admin.event_batches) == 1005
    assert max(len(batch["events"]) for batch in admin.event_batches) <= 100
    assert len(admin.event_batches) >= 11
    assert admin.finishes[0]["metadata"]["repeatable"] is False


@pytest.mark.asyncio
async def test_lost_finish_replays_without_new_target(tmp_path: Path) -> None:
    admin = AdminServer(Claim())
    admin.fail_finishes = 1
    executor = OfflineExecutor()
    settings = RunnerConfig(admin.url, "secret", tmp_path / "state", "test", poll_interval=0.01)
    try:
        runner = PullRunner(settings, executor=executor)
        await runner.run_once()
        assert admin.finishes == []
        restored = PullRunner(settings, executor=executor)
        assert await restored.run_once() is None
    finally:
        admin.close()
    assert executor.calls == 1
    assert admin.finishes == [{"status": "pass", "reason": None, "metadata": {}}]


@pytest.mark.asyncio
async def test_two_runners_sharing_spool_start_target_once(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class ConcurrentExecutor(OfflineExecutor):
        async def execute(self, job, context):
            self.calls += 1
            started.set()
            await release.wait()
            return ExecutionResult(status="pass")

    executor = ConcurrentExecutor()
    settings = config(tmp_path)
    first = PullRunner(settings, executor=executor)
    second = PullRunner(settings, executor=executor)
    first_attempt = asyncio.create_task(first.deliver_job(vars(Claim())))
    await started.wait()

    other = await second.deliver_job(vars(Claim()))
    release.set()
    result = await first_attempt

    assert other.status == "unverified"
    assert result.status == "pass"
    assert executor.calls == 1
