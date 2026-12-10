import asyncio
import json
import os
import stat
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from harbor_support import ScriptedJudge, ScriptedSimulator, write_scenarios

import simulhausen as sim
from simulhausen.cli import main
from simulhausen.harbor import judge as judge_module
from simulhausen.harbor.spec import load_scenarios


def read_events(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_nested_spans_are_live_while_the_adapter_is_blocked(tmp_path: Path) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    files: list[Path] = []

    async def blocked(request: sim.AgentInput) -> str:
        with sim.event_span("model", "generate"), sim.event_span("tool", "lookup"):
            entered.set()
            await release.wait()
            return "sensitive result"

    with sim.event_streams(tmp_path, on_open=files.append):
        task = asyncio.create_task(
            sim.run(
                "../../sensitive name",
                "sensitive description",
                [sim.function_adapter(blocked)],
                [sim.user("sensitive question"), sim.agent()],
            )
        )
        try:
            await asyncio.wait_for(entered.wait(), 5)
            [file] = files
            prefix = file.read_bytes()
            rows = read_events(file)
            target, model, tool = rows[-3:]
            assert [r["phase"] for r in (target, model, tool)] == ["started"] * 3
            assert [(r["kind"], r["name"]) for r in (target, model, tool)] == [
                ("target", "call"),
                ("model", "generate"),
                ("tool", "lookup"),
            ]
            assert target["boundary"] == "adapter"
            assert model["parent_id"] == target["span_id"]
            assert tool["parent_id"] == model["span_id"]
        finally:
            release.set()
            result = await task
    rows = read_events(file)
    assert file.read_bytes().startswith(prefix)
    assert file.stem == result.attempt_id
    assert {r["attempt_id"] for r in rows} == {file.stem}
    assert [r["elapsed_s"] for r in rows] == sorted(r["elapsed_s"] for r in rows)
    assert all(datetime.fromisoformat(r["timestamp"]).utcoffset() is not None for r in rows)
    assert {r["span_id"] for r in rows if r["phase"] == "started"} == {
        r["span_id"] for r in rows if r["phase"] == "ended" and r["outcome"] == "ok"
    }
    assert "sensitive" not in file.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(file.stat().st_mode) == 0o600


async def test_http_request_and_retry_are_visible_before_response(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files: list[Path] = []
    observed: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        rows = read_events(files[0])
        event = rows[-1]
        assert event["kind"] == "http" and event["phase"] == "started"
        assert event["name"] == "POST /chat/completions"
        assert event["parent_id"] == next(r["span_id"] for r in rows if r["kind"] == "target")
        observed.append(event)
        if len(observed) == 1:
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]})

    adapter = sim.openai_chat_adapter(
        "https://private-server.invalid/private-tenant",
        model="private-model",
        api_key="private-key",
        retries=1,
        retry_delay=0,
        transport=httpx.MockTransport(respond),
    )
    with sim.event_streams(tmp_path, on_open=files.append):
        await sim.run("HTTP", "Observe the request", [adapter], [sim.user("private-input"), sim.agent()])
    assert [event["request_attempt"] for event in observed] == [1, 2]
    assert len({event["span_id"] for event in observed}) == 2
    assert "private-" not in files[0].read_text()
    assert main(["watch", str(files[0]), "--once"]) == 0
    assert "http POST /chat/completions request_attempt=2" in capsys.readouterr().out


async def test_trials_have_independent_streams_and_only_real_helper_calls(tmp_path: Path) -> None:
    def participants() -> list[object]:
        return [sim.function_adapter(lambda _: "reply"), ScriptedSimulator("hello"), ScriptedJudge(["criterion"])]

    script = [sim.user(), sim.agent(), sim.judge()]
    with sim.event_streams(tmp_path / "default"):
        first = await sim.run_trials(
            "test", "", participants, script, trials=2, concurrency=2, events_dir=tmp_path / "actual", cache_key="v1"
        )
        repeated = await sim.run_trials("test", "", participants, script, trials=2, concurrency=2, cache_key="v1")
    for result in first.results:
        rows = read_events(tmp_path / "actual" / f"{result.attempt_id}.jsonl")
        assert rows[-1]["verdict"] == "pass"
        assert rows[0]["trial"] == result.trial
        assert rows[0]["parent_id"] is None
        assert {(r["kind"], r["name"]) for r in rows if r["kind"] in {"simulator", "judge"}} == {
            ("simulator", "next_message"),
            ("judge", "judge"),
            ("judge", "score"),
        }
    for result in repeated.results:
        rows = read_events(tmp_path / "default" / f"{result.attempt_id}.jsonl")
        assert not any(r["kind"] in {"simulator", "judge"} for r in rows)
        assert any(r["kind"] == "target" for r in rows)


async def test_error_events_exclude_exception_text(tmp_path: Path) -> None:
    def broken(request: sim.AgentInput) -> str:
        raise RuntimeError("sensitive diagnostic")

    files: list[Path] = []
    with sim.event_streams(tmp_path, on_open=files.append), pytest.raises(RuntimeError, match="sensitive diagnostic"):
        await sim.run("case", "", [sim.function_adapter(broken)], [sim.agent()])
    [file] = files
    assert [r["kind"] for r in read_events(file) if r.get("outcome") == "error"] == ["target", "step", "attempt"]
    assert read_events(file)[-1]["verdict"] == "fail"
    assert "sensitive" not in file.read_text()


def stalled_target():
    async def reply(request: sim.AgentInput) -> str:
        await asyncio.Event().wait()
        return ""

    return sim.function_adapter(reply)


def test_killing_harbor_play_preserves_the_unfinished_call(tmp_path: Path) -> None:
    path = write_scenarios(
        tmp_path / "case.json",
        {
            "id": "stalled",
            "name": "stalled",
            "description": "sensitive description",
            "target": {"type": "python", "factory": "test_events:stalled_target"},
            "script": [{"user": "sensitive message"}, {"agent": True}],
        },
    )
    out = tmp_path / "agent"
    with subprocess.Popen(
        [sys.executable, "-m", "simulhausen", "harbor", "play", "--scenario", str(path), "--out", str(out)],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parent)},
        stderr=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    pytest.fail(f"play exited before the target call: {child.communicate()[1]}")
                files = list((out / "events").glob("*.jsonl"))
                if files and b'"kind":"target"' in files[0].read_bytes():
                    break
                time.sleep(0.02)
            else:
                pytest.fail("play never entered the target call")
        finally:
            child.kill()
            _, stderr = child.communicate(timeout=10)
    [file] = files
    assert f"Live events: {file}" in stderr
    rows = read_events(file)
    assert rows[-1]["phase"] == "started" and rows[-1]["kind"] == "target"
    assert rows[-1]["boundary"] == "adapter"
    assert json.loads((out / "transcript.json").read_text())["thread_id"] == file.stem


@pytest.mark.parametrize("duplicate", [False, True])
def test_harbor_streams_link_the_verifier_to_the_played_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, duplicate: bool
) -> None:
    examples = Path(__file__).resolve().parents[1] / "examples"
    monkeypatch.syspath_prepend(str(examples))
    spec = load_scenarios(examples / "refund-once.toml")[0]
    assert spec.target is not None
    spec.target["allow_duplicate"] = duplicate
    spec.criteria = ["sensitive criterion"]
    path = write_scenarios(tmp_path / "scenario.json", spec.to_json_dict())
    monkeypatch.setattr(judge_module, "build_judge", lambda spec, model: ScriptedJudge(spec.criteria))
    events = tmp_path / "custom-events"
    out = tmp_path / "output"
    args = ["--scenario", str(path), "--out", str(out), "--events-dir", str(events)]
    assert main(["harbor", "play", *args]) == 0
    assert main(["harbor", "judge", *args, "--transcript", str(out / "transcript.json")]) == 0
    assert main(["harbor", "run", *args]) == 0

    streams = {rows[0]["name"]: rows for file in events.glob("*.jsonl") if (rows := read_events(file))}
    play, judge, run = streams["play"], streams["judge"], streams["run"]
    verdict = "fail" if duplicate else "pass"
    for stream in (judge, run):
        checks = [e for e in stream if e["kind"] == "check" and e["phase"] == "ended"]
        assert [(e["check"], e["outcome"], e["verdict"]) for e in checks] == [
            (1, "ok", "pass"),
            (2, "ok", "pass"),
            (3, "ok", verdict),
        ]
        assert stream[-1]["outcome"] == "ok" and stream[-1]["verdict"] == verdict
        assert all("verdict" not in e for e in stream if e["phase"] == "started")
    grade_end = next(e for e in run if e["name"] == "grade" and e["phase"] == "ended")
    assert grade_end["outcome"] == "ok" and grade_end["verdict"] == verdict
    assert all("verdict" not in e for e in play)
    assert judge[0]["attempt_id"] == play[0]["stream_id"]
    assert judge[0]["stream_id"] != play[0]["stream_id"]
    assert judge[0]["parent_id"] is None
    assert {r["kind"] for r in judge} == {"attempt", "check", "judge"}
    assert run[0]["stream_id"] == json.loads((out / "simulhausen-result.json").read_text())["attempt_id"]
    assert {r["kind"] for r in run} >= {"attempt", "phase", "step", "snapshot", "target", "judge", "check"}
    steps = [r for r in run if r["kind"] == "step" and r["phase"] == "started"]
    assert [(r["step"], r["name"]) for r in steps] == [(i, s.kind) for i, s in enumerate(spec.steps)]
    snapshot = next(r for r in run if r["kind"] == "snapshot")
    assert steps[snapshot["step"]]["span_id"] == snapshot["parent_id"]
    for file in events.glob("*.jsonl"):
        text = file.read_text()
        assert "sensitive" not in text and '"cents"' not in text and '"order"' not in text


def test_an_unusable_event_directory_preserves_the_existing_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    directory = tmp_path / "events"
    directory.write_text("existing")
    path = write_scenarios(
        tmp_path / "case.json",
        {
            "id": "test",
            "name": "test",
            "description": "test",
            "target": {"type": "python", "factory": "harbor_support:support_agent"},
            "script": [{"user": "hello"}, {"agent": True}],
        },
    )
    assert main(["harbor", "play", "--scenario", str(path), "--out", str(tmp_path)]) == 2
    assert "could not create a local event stream" in capsys.readouterr().err
    assert directory.read_text() == "existing"
