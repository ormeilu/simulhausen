from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

from simulhausen.remote_runner.execution import ScenarioExecutor
from simulhausen.remote_runner.registry import EnvironmentRegistry
from simulhausen.remote_runner.store import DurableStore, ExecutionContext


def claim(job_id: str = "33333333-3333-3333-3333-333333333333") -> dict:
    scenario = json.dumps(
        {
            "id": "refund-once",
            "name": "Refund once",
            "description": "Ask twice",
            "target": {"type": "registered", "name": "refund"},
            "checks": [{"type": "reply_contains", "text": "ok"}],
            "script": [{"agent": "ok"}],
        }
    )
    return {
        "job_id": job_id,
        "attempt_id": job_id,
        "scenario_id": "refund-once",
        "scenario_text": scenario,
        "format": "json",
        "environment": "test",
        "operation": "execute",
        "run_id": "run-1",
        "project_id": "project-1",
        "revision": 1,
        "scenario_sha256": hashlib.sha256(scenario.encode()).hexdigest(),
        "manifest": {},
    }


@pytest.mark.asyncio
async def test_registered_pytest_suite_streams_events_and_report(tmp_path: Path) -> None:
    suite = tmp_path / "test_registered.py"
    suite.write_text(
        """
import asyncio
import simulhausen as sim


def test_registered_target():
    async def reply(input):
        return 'ok'
    result = asyncio.run(sim.run(
        name='code authored', description='registered test',
        agents=[sim.function_adapter(reply)], script=[sim.user('hello'), sim.agent()],
    ))
    assert result.success
"""
    )
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(
        f"""
[environments.test]
backend = "local"
[environments.test.suites.refund]
command = [{json.dumps(sys.executable)}, "-m", "pytest", {json.dumps(str(suite))}]
cwd = {json.dumps(str(tmp_path))}
"""
    )
    claimed = claim()
    claimed["manifest"] = {"suite": "refund", "command": ["python", "-c", "import os"]}
    store = DurableStore(tmp_path / "state")
    job = store.add_job(claimed)
    context = ExecutionContext(store, job)

    result = await ScenarioExecutor(EnvironmentRegistry.from_file(registry_path, "test")).execute(job, context)

    assert result.status == "pass", result.reason
    artifacts = dict(store.artifacts(job.job_id))
    report = json.loads(artifacts["pytest-report.json"])
    assert len(report["scenarios"]) == 1
    assert b"1 passed" in artifacts["pytest-output.txt"]
    assert store.stream_ids(job.job_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("verdict", "status"), [("pass", "pass"), ("fail", "fail"), ("warn", "unverified"), (None, "unverified")]
)
async def test_harbor_backend_collects_evidence_and_translates_verdict(
    tmp_path: Path, verdict: str | None, status: str
) -> None:
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "transcript.json").write_text(json.dumps({"messages": [], "snapshots": []}))
    (evidence / "transcript.md").write_text("transcript\n")
    (evidence / "trajectory.json").write_text("{}")
    raw_result = json.dumps(
        {"status": verdict, "reason": "SDK verdict", "attempt_id": "sdk", "record": {"attempt_id": "sdk"}}
    ).encode()
    if verdict is not None:
        (evidence / "simulhausen-result.json").write_bytes(raw_result)
    fake = tmp_path / "fake_harbor.py"
    fake.write_text(
        f"""
import json
import shutil
import sys
from pathlib import Path
job = sys.argv[sys.argv.index('--job-name') + 1]
trial = Path('jobs') / job / 'refund-once__trial'
for phase in ('agent', 'verifier'):
    events = trial / phase / 'events'
    events.mkdir(parents=True)
    (events / (phase + '.jsonl')).write_text(json.dumps({{'phase': 'started', 'source': phase}}) + '\\n')
for name in ('transcript.json', 'transcript.md', 'trajectory.json'):
    shutil.copyfile(Path({str(evidence)!r}) / name, trial / 'verifier' / name)
if {verdict is not None}:
    shutil.copyfile(Path({str(evidence)!r}) / 'simulhausen-result.json', trial / 'verifier' / 'simulhausen-result.json')
print('harbor completed')
raise SystemExit({1 if verdict in ("warn", None) else 0})
"""
    )
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(
        f"""
[environments.test]
backend = "harbor"
[environments.test.targets.refund]
type = "agentos"
base_url = "http://agent-api:7777"
agent_id = "support"
[environments.test.harbor]
command = [{json.dumps(sys.executable)}, {json.dumps(str(fake))}, "--job-name", "{{job_id}}"]
simulhausen_spec = "simulhausen==0.4.0"
"""
    )
    claimed = claim()
    store = DurableStore(tmp_path / "state")
    job = store.add_job(claimed)
    context = ExecutionContext(store, job)

    result = await ScenarioExecutor(EnvironmentRegistry.from_file(registry_path, "test")).execute(job, context)

    assert result.status == status, result.reason
    artifacts = dict(store.artifacts(job.job_id))
    assert artifacts["harbor-output.txt"] == b"harbor completed\n"
    assert artifacts["trajectory.json"] == b"{}"
    assert artifacts["transcript.json"] == (evidence / "transcript.json").read_bytes()
    events = [json.loads(line) for line in artifacts["events.jsonl"].splitlines()]
    assert {event["event"]["source"] for event in events} == {"agent", "verifier"}
    if verdict is not None:
        result_json = json.loads(artifacts["result.json"])
        assert result_json["status"] == verdict
        assert result_json["attempt_id"] == result_json["record"]["attempt_id"] == job.job_id
        assert artifacts["harbor-result.json"] == raw_result
    else:
        assert "result.json" not in artifacts
    assert len(store.stream_ids(job.job_id)) == 2
    for stream in store.stream_ids(job.job_id):
        assert stream.startswith("harbor:")
        assert len(stream) <= 200 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", stream)
    assert (tmp_path / "state" / "jobs" / job.job_id / "tasks" / "refund-once" / "task.toml").is_file()


@pytest.mark.asyncio
async def test_pytest_subprocess_filters_secrets_and_uses_allowlist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    suite = tmp_path / "test_environment.py"
    suite.write_text(
        """
import os

def test_environment():
    assert os.environ['VISIBLE_SETTING'] == 'visible'
    assert 'RUNNER_SECRET' not in os.environ
    assert 'UNRELATED_SECRET' not in os.environ
"""
    )
    monkeypatch.setenv("VISIBLE_SETTING", "visible")
    monkeypatch.setenv("RUNNER_SECRET", "do-not-share")
    monkeypatch.setenv("UNRELATED_SECRET", "do-not-share")
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(
        f"""
[environments.test]
[environments.test.suites.refund]
command = [{json.dumps(sys.executable)}, "-m", "pytest", {json.dumps(str(suite))}]
env_passthrough = ["VISIBLE_SETTING"]
"""
    )
    store = DurableStore(tmp_path / "state")
    job = store.add_job({**claim(), "manifest": {"suite": "refund"}})
    executor = ScenarioExecutor(EnvironmentRegistry.from_file(registry_path, "test"), sensitive_env=("RUNNER_SECRET",))

    result = await executor.execute(job, ExecutionContext(store, job))

    assert result.status == "pass", result.reason


@pytest.mark.asyncio
@pytest.mark.parametrize(("body", "expected"), [("", "unverified"), ("def test_fail():\n    assert False\n", "fail")])
async def test_pytest_collection_and_test_failures_stay_distinct(tmp_path: Path, body: str, expected: str) -> None:
    suite = tmp_path / "test_outcome.py"
    suite.write_text(body)
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(
        f"""
[environments.test]
[environments.test.suites.refund]
command = [{json.dumps(sys.executable)}, "-m", "pytest", {json.dumps(str(suite))}]
"""
    )
    store = DurableStore(tmp_path / "state")
    job = store.add_job({**claim(), "manifest": {"suite": "refund"}})

    result = await ScenarioExecutor(EnvironmentRegistry.from_file(registry_path, "test")).execute(
        job, ExecutionContext(store, job)
    )

    assert result.status == expected
