from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from agno.models.response import ToolExecution
from pydantic import ValidationError

from simulhausen.harbor.export import ExportOptions, export_tasks
from simulhausen.harbor.judge import judge_transcript
from simulhausen.harbor.registered_checks import provider_for
from simulhausen.harbor.spec import ScenarioSpec
from simulhausen.harbor.transcript import Transcript, read_transcript
from simulhausen.types import ScenarioStatus

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import JsonValue

    from simulhausen.harbor.transcript import WorldSnapshot
    from simulhausen.types import ScenarioState


def single_refund(state: ScenarioState, *, params: dict[str, JsonValue], snapshot: WorldSnapshot | None) -> bool | None:
    if snapshot is None or not isinstance(snapshot.value, list):
        return None
    passed = (
        [message["content"] for message in state.messages] == params["messages"]
        and snapshot.value == [{"order": "1042", "refunds": 1}]
        and state.tool_call_names() == ["refund"]
        and state.world is None
    )
    state.messages.clear()
    state.tool_executions.clear()
    snapshot.value.clear()
    params.clear()
    return passed


def broken_check(*args: object, **kwargs: object) -> bool:
    raise RuntimeError("private diagnostic detail")


def bad_return(*args: object, **kwargs: object) -> str:
    return "true"


def no_evidence(*args: object, **kwargs: object) -> None:
    return None


def always_passes(*args: object, **kwargs: object) -> bool:
    return True


def always_fails(*args: object, **kwargs: object) -> bool:
    return False


def _install(root: Path, distribution: str, **checks: str) -> None:
    package = root / f"{distribution}-1.2.3.dist-info"
    package.mkdir()
    (package / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {distribution}\nVersion: 1.2.3\n")
    (package / "entry_points.txt").write_text(
        "[simulhausen.checks]\n" + "".join(f"{alias} = {reference}\n" for alias, reference in checks.items())
    )


def _scenario(**fields: object) -> ScenarioSpec:
    return ScenarioSpec.model_validate(
        {"id": "refund-once", "name": "Refund test", "description": "Refund a duplicate charge.", **fields}
    )


def _transcript(**fields: object) -> Transcript:
    return Transcript.model_validate(
        {
            "simulhausen_version": "test-version",
            "scenario": {"id": "refund-once", "name": "Refund test", "description": "Refund a duplicate charge."},
            "thread_id": "recorded-refund",
            "turns": 2,
            "stop_reason": "script_end",
            "messages": [
                {"role": "user", "content": "Refund it"},
                {"role": "assistant", "content": "Refunded"},
                {"role": "user", "content": "Please check again"},
                {"role": "assistant", "content": "Already refunded"},
            ],
            **fields,
        }
    )


@pytest.mark.asyncio
async def test_registered_check_regrades_prefix_and_named_snapshot_from_saved_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(tmp_path, "refund_checks", **{"single-refund": f"{__name__}:single_refund"})
    monkeypatch.syspath_prepend(str(tmp_path))
    provider = provider_for("single-refund")
    assert provider is not None
    assert (provider.distribution, provider.version) == ("refund_checks", "1.2.3")

    spec = _scenario(
        script=[
            {"user": "Refund it"},
            {"agent": True},
            {"capture": {"name": "initial", "reader": "ledger"}},
            {
                "check": {
                    "type": "registered",
                    "check": "single-refund",
                    "name": "one-refund-before-follow-up",
                    "params": {"messages": ["Refund it", "Refunded"]},
                    "snapshot": "initial",
                }
            },
            {"user": "Please check again"},
            {"agent": True},
            {"capture": {"name": "later", "reader": "ledger"}},
            {
                "check": {
                    "type": "snapshot_equals",
                    "snapshot": "initial",
                    "expected": [{"order": "1042", "refunds": 1}],
                }
            },
        ],
        checks=[{"type": "reply_contains", "text": "Already refunded"}],
    )
    transcript = _transcript(
        agent_turns=[
            {"message_index": 1, "tools": [ToolExecution(tool_name="refund").to_dict()]},
            {"message_index": 3, "tools": [ToolExecution(tool_name="check_refund").to_dict()]},
        ],
        checkpoints=[
            {"kind": "check", "step": 3, "message_count": 2},
            {"kind": "check", "step": 7, "message_count": 4},
        ],
        snapshots=[
            {"name": "initial", "reader": "ledger", "step": 2, "value": [{"order": "1042", "refunds": 1}]},
            {"name": "later", "reader": "ledger", "step": 6, "value": [{"order": "1042", "refunds": 2}]},
        ],
    )
    path = tmp_path / "transcript.json"
    path.write_text(transcript.model_dump_json())
    saved = read_transcript(path)
    first = await judge_transcript(spec, saved)
    again = await judge_transcript(spec, saved)

    assert first.status == again.status == ScenarioStatus.PASS
    assert [check.passed for check in first.checks] == [True, True, True]
    assert first.checks == again.checks
    check = first.to_json_dict(None)["checks"][1]
    assert check["name"] == "one-refund-before-follow-up"
    assert check["snapshot"] == "initial"
    assert check["provider"] == {
        "distribution": "refund_checks",
        "version": "1.2.3",
        "entry_point": f"{__name__}:single_refund",
    }


@pytest.mark.asyncio
async def test_registered_check_failure_is_local_and_later_checks_still_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path,
        "registered_checks_fixture",
        ambiguous="invalid_installed_module:do_not_import",
        broken=f"{__name__}:broken_check",
        invalid=f"{__name__}:bad_return",
        abstain=f"{__name__}:no_evidence",
        unimportable="invalid_installed_module:handler",
        passing=f"{__name__}:always_passes",
        failing=f"{__name__}:always_fails",
    )
    _install(tmp_path, "conflicting_checks_fixture", ambiguous="invalid_installed_module:do_not_import")
    monkeypatch.syspath_prepend(str(tmp_path))
    aliases = ["missing", "ambiguous", "broken", "invalid", "abstain", "unimportable", "passing", "failing"]
    result = await judge_transcript(
        _scenario(checks=[{"type": "registered", "check": alias} for alias in aliases]),
        _transcript(),
    )

    assert result.status == ScenarioStatus.FAIL
    assert [check.passed for check in result.checks] == [None] * 6 + [True, False]
    reasons = [check.reasoning for check in result.checks[:6]]
    assert reasons == [
        "No installed check provides alias 'missing'.",
        "Multiple installed checks provide alias 'ambiguous'.",
        "Registered check raised RuntimeError.",
        "Registered check must return bool or None.",
        "Registered check could not establish a verdict.",
        "Registered check raised ModuleNotFoundError.",
    ]
    assert "private diagnostic detail" not in json.dumps(result.to_json_dict(None))
    assert result.checks[2].provider is not None
    assert result.checks[1].provider is None


@pytest.mark.asyncio
async def test_registered_check_cannot_read_a_later_capture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(tmp_path, "later_capture_fixture", passing=f"{__name__}:always_passes")
    monkeypatch.syspath_prepend(str(tmp_path))
    result = await judge_transcript(
        _scenario(
            script=[
                {"check": {"type": "registered", "check": "passing", "snapshot": "later"}},
                {"capture": {"name": "later", "reader": "ledger"}},
            ],
            checks=[{"type": "registered", "check": "passing", "snapshot": "later"}],
        ),
        _transcript(
            checkpoints=[{"kind": "check", "step": 0, "message_count": 0}],
            snapshots=[{"name": "later", "reader": "ledger", "step": 1, "value": None}],
        ),
    )
    assert result.status == ScenarioStatus.WARN
    assert [check.passed for check in result.checks] == [True, None]
    assert result.checks[1].reasoning == "Capture 'later' is unavailable at this check."


def test_agent_phase_round_trip_drops_registered_check_parameters(tmp_path: Path) -> None:
    spec = _scenario(
        script=[
            {
                "check": {
                    "type": "registered",
                    "check": "refund-alias",
                    "name": "private-criterion",
                    "params": {"amount": 49, "review": "private-expectation", "allowance": None},
                    "snapshot": "private-capture-reference",
                }
            }
        ],
        checks=[{"type": "registered", "check": "standalone-verifier"}],
    )
    path = tmp_path / "source.json"
    path.write_text(json.dumps(spec.to_json_dict()))
    (task,) = export_tasks([path], ExportOptions(output_dir=tmp_path / "tasks", simulhausen_spec="simulhausen"))
    agent_file = json.loads((task / "environment" / "scenario.json").read_text())
    verifier_file = json.loads((task / "tests" / "scenario.json").read_text())
    assert agent_file["script"] == [{"check": {"type": "registered", "check": "verifier-only", "params": {}}}]
    assert agent_file["checks"] == []
    assert ScenarioSpec.model_validate(agent_file).checkpoint_steps() == [0]
    assert verifier_file["script"][0]["check"]["params"]["allowance"] is None

    with pytest.raises(ValidationError, match="pattern"):
        _scenario(checks=[{"type": "registered", "check": "scenario_file:callable"}])
