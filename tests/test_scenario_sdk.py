import asyncio
import json
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from agno.models.response import ToolExecution
from harbor_support import TARGET
from pydantic import JsonValue, ValidationError

import simulhausen as sim
from simulhausen.cli import main
from simulhausen.harbor.judge import judge_transcript
from simulhausen.harbor.play import _dialogue, play, play_and_judge
from simulhausen.harbor.spec import ScenarioSpec, load_scenarios
from simulhausen.harbor.targets import build_target
from simulhausen.harbor.transcript import Transcript, trajectory

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _scenario(script: list[dict[str, Any]], **fields: Any) -> ScenarioSpec:
    return ScenarioSpec.model_validate(
        {"name": "Dispatch an order", "description": "Internal dispatch", "script": script, **fields}
    )


@pytest.mark.parametrize(
    ("visibility", "tools", "expected"),
    [
        ("none", [], [None, None, None]),
        ("complete", [], [False, True, False]),
        ("partial", [ToolExecution(tool_name="dispatch")], [True, False, True]),
        ("partial", [ToolExecution(tool_name="dispatch", tool_call_error=True)], [None, False, None]),
        ("partial", [ToolExecution(tool_name="dispatch", requires_confirmation=True)], [None, False, None]),
    ],
)
async def test_custom_adapter_evidence_contract(visibility: Any, tools: list[ToolExecution], expected: list) -> None:
    spec = _scenario(
        [{"user": "dispatch"}, {"agent": True}, {"agent": "fixed reply"}],
        checks=[
            {"type": "tool_called", "tool": "dispatch"},
            {"type": "tool_not_called", "tool": "dispatch"},
            {"type": "tools_in_order", "tools": ["dispatch"]},
        ],
    )
    adapter = sim.function_adapter(
        lambda _: sim.AgentTurn("reply", tools=tools),
        capabilities=sim.AdapterCapabilities(tool_requests=visibility, tool_executions=visibility),
    )
    played = await _dialogue(spec, TARGET, adapter, None, None, False)
    restored = Transcript.model_validate_json(played.model_dump_json())
    grade = await judge_transcript(spec, restored)

    assert [check.passed for check in grade.checks] == expected
    expected_status = sim.ScenarioStatus.FAIL if False in expected else sim.ScenarioStatus.WARN
    assert grade.status is expected_status
    reward = grade.reward("detailed", "zero")
    assert reward is not None
    assert ["check_" + str(index) in reward for index in range(1, 4)] == [value is not None for value in expected]
    if expected_status is sim.ScenarioStatus.WARN:
        assert "complete evidence" in grade.result.failure_summary()


async def test_turn_capability_overrides_and_legacy_transcripts_keep_observed_evidence() -> None:
    full = sim.AdapterCapabilities(tool_requests="complete", tool_executions="complete")
    spec = _scenario(
        [
            {"user": "first"},
            {"agent": True},
            {"check": {"type": "tool_not_called", "tool": "dispatch"}},
            {"user": "second"},
            {"agent": True},
        ],
        checks=[{"type": "tool_not_called", "tool": "dispatch"}],
    )
    adapter = sim.function_adapter(
        lambda input: sim.AgentTurn(
            "reply", capabilities=full if input.last_new_user_message_str() == "first" else None
        )
    )
    played = await _dialogue(spec, TARGET, adapter, None, None, False)
    grade = await judge_transcript(spec, played)
    assert [check.passed for check in grade.checks] == [None, True]
    assert grade.status is sim.ScenarioStatus.WARN

    legacy = played.model_copy(update={"agent_turns": []})
    regrade = await judge_transcript(spec, legacy)
    assert [check.passed for check in regrade.checks] == [None, None]


def test_cli_reports_a_reply_only_tool_check_as_inconclusive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLES))
    spec = _scenario(
        [{"user": "dispatch"}, {"agent": True}],
        checks=[{"type": "tool_not_called", "tool": "dispatch"}],
        target={"type": "python", "factory": "delayed_delivery:desk"},
    )
    path = tmp_path / "reply-only.json"
    path.write_text(json.dumps(spec.to_json_dict()))
    assert main(["harbor", "run", "--scenario", str(path), "--out", str(tmp_path)]) == 2
    assert "check 1 inconclusive" in capsys.readouterr().out
    result = json.loads((tmp_path / "simulhausen-result.json").read_text())
    assert result["checks"][0]["passed"] is None
    assert result["status"] == "warn"


async def test_declarative_world_can_regrade_and_repeat_using_recorded_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLES))
    [spec] = load_scenarios(EXAMPLES / "delayed-delivery.toml")
    assert spec.target is not None
    first = await play_and_judge(spec, spec.target)
    source = first.transcript
    assert first.status is sim.ScenarioStatus.PASS
    assert source is not None
    assert source.world_seed == 42
    assert [wait.status for wait in source.job_waits] == ["completed"]
    assert first.to_json_dict(None)["checks"][0]["snapshot"] == "queued"
    assert first.to_json_dict(None)["checks"][0]["name"] == "dispatch-queued"
    assert source.generated_inputs["order"] == source.snapshots[0].value
    assert source.snapshots[1].value == ["dispatch"]
    assert source.messages[-1].sender == "warehouse"
    assert source.messages[-1].recipient == "agent"
    assert trajectory(source)["steps"][-1]["extra"]["sender"] == "warehouse"
    restored = Transcript.model_validate_json(source.model_dump_json())
    regrade = await judge_transcript(spec, restored)
    assert regrade.status is sim.ScenarioStatus.PASS
    assert regrade.result.messages[-1]["sender"] == "warehouse"
    assert "warehouse -> agent (chat)" in restored.to_state().transcript()

    delayed_delivery = import_module("delayed_delivery")
    original_world = delayed_delivery.world

    def altered() -> sim.WorldRegistry:
        registry = original_world()
        registry.generators = {"order": lambda rng, params: {"id": "updated generator"}}
        return registry

    monkeypatch.setattr(delayed_delivery, "world", altered)

    async def preflight(adapter: sim.AgentAdapter, world: sim.AttemptWorld) -> None:
        assert await world.read_snapshot("initial_order", adapter) == source.generated_inputs["order"]
        assert await world.read_snapshot("pending_jobs", adapter) == []

    repeated = await _dialogue(
        spec, spec.target, build_target(spec.target), None, None, False, replay=restored, before_input=preflight
    )
    fresh = await play(spec, spec.target)
    assert repeated.generated_inputs == source.generated_inputs
    assert fresh.generated_inputs == {"order": {"id": "updated generator"}}
    assert repeated.thread_id != source.thread_id
    assert repeated.snapshots == source.snapshots
    assert fresh.snapshots[0].value != source.snapshots[0].value


@pytest.mark.parametrize(
    ("condition", "status", "wait_status"),
    [
        ("completed", sim.ScenarioStatus.PASS, "completed"),
        ("pending", sim.ScenarioStatus.FAIL, "pending"),
        ("failed", sim.ScenarioStatus.FAIL, "failed"),
        ("broken", sim.ScenarioStatus.WARN, "unavailable"),
        ("hung", sim.ScenarioStatus.WARN, "unavailable"),
        ("invalid", sim.ScenarioStatus.WARN, "unavailable"),
        ("missing", sim.ScenarioStatus.WARN, None),
    ],
)
async def test_job_deadline_distinguishes_product_failure_from_infrastructure(
    monkeypatch: pytest.MonkeyPatch, condition: Any, status: sim.ScenarioStatus, wait_status: str | None
) -> None:
    import simulhausen.harbor.play as player

    async def probe(handle: object) -> sim.JobStatus:
        assert handle == "job-id"
        if condition == "hung":
            await asyncio.sleep(10)
        if condition == "broken":
            raise ConnectionError("queue unavailable")
        return condition

    job = sim.Job(lambda params: "job-id", probe, lambda handle: {"id": str(handle)})
    monkeypatch.setattr(
        player,
        "_world_registry",
        lambda _: sim.WorldRegistry(jobs={} if condition == "missing" else {"dispatch": job}, operation_timeout=0.01),
    )
    spec = _scenario(
        [
            {"start_job": {"name": "order", "job": "dispatch"}},
            {"wait_job": {"name": "order", "timeout": 0.02, "poll_interval": 0.005}},
        ]
    )
    judgement = await play_and_judge(spec, TARGET)
    assert judgement.status is status
    transcript = judgement.transcript
    assert transcript is not None
    assert [wait.status for wait in transcript.job_waits] == ([wait_status] if wait_status else [])
    if condition == "pending":
        assert "still pending" in judgement.result.failure_summary()


async def test_snapshot_freezes_state_between_named_mutations(monkeypatch: pytest.MonkeyPatch) -> None:
    import simulhausen.harbor.play as player

    attempts: list[dict[str, JsonValue]] = []

    def factory(config: Any) -> sim.WorldRegistry:
        observed: dict[str, JsonValue] = {}
        attempts.append(observed)
        return sim.WorldRegistry(mutations={"set": observed.update}, observations={"read": lambda: observed})

    monkeypatch.setattr(player, "_world_registry", factory)
    spec = _scenario(
        [
            {"capture": {"name": "before", "reader": "read"}},
            {"mutate": {"name": "set", "params": {"status": "ready"}}},
            {"capture": {"name": "after", "reader": "read"}},
        ],
        checks=[
            {"type": "snapshot_equals", "snapshot": "before", "expected": {}},
            {"type": "snapshot_equals", "snapshot": "after", "expected": {"status": "ready"}},
        ],
    )
    assert (await play_and_judge(spec, TARGET)).status is sim.ScenarioStatus.PASS
    assert (await play_and_judge(spec, TARGET)).status is sim.ScenarioStatus.PASS
    assert attempts[0] is not attempts[1]


async def test_job_activity_leaves_tool_coverage_incomplete_after_it_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    import simulhausen.harbor.play as player

    job = sim.Job(lambda params: "job-id", lambda handle: "completed", lambda handle: None)
    monkeypatch.setattr(player, "_world_registry", lambda _: sim.WorldRegistry(jobs={"dispatch": job}))
    negative = {"type": "tool_not_called", "tool": "dispatch"}
    spec = _scenario(
        [
            {"check": negative},
            {"start_job": {"name": "order", "job": "dispatch"}},
            {"check": negative},
            {"wait_job": {"name": "order", "timeout": 1}},
        ],
        checks=[negative],
    )
    grade = await play_and_judge(spec, TARGET)
    assert grade.status is sim.ScenarioStatus.WARN
    assert [check.passed for check in grade.checks] == [None, True, None, True]
    assert grade.transcript is not None
    restored = Transcript.model_validate_json(grade.transcript.model_dump_json())
    assert (await judge_transcript(spec, restored)).checks == grade.checks


async def test_named_simulated_users_receive_only_their_own_routed_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    import simulhausen.harbor.play as player

    seen: dict[str, tuple[dict[str, JsonValue], list[str]]] = {}
    target_inputs: list[sim.AgentInput] = []

    def simulator(declaration, scenario, model) -> sim.UserSimulatorAgent:
        class FakeUser(sim.UserSimulatorAgent):
            async def next_message(self, state: sim.ScenarioState) -> str:
                seen[declaration.goal] = (declaration.facts, [message["content"] for message in state.messages])
                assert "Internal dispatch" not in state.description
                assert "Reply to desk on the sms channel." in state.description
                return declaration.goal

        return FakeUser()

    def target(input: sim.AgentInput) -> sim.AgentTurn:
        target_inputs.append(input)
        tool = ToolExecution(tool_name="lookup")
        return sim.AgentTurn(input.last_new_user_message_str(), tools=[tool])

    monkeypatch.setattr(player, "build_participant_simulator", simulator)
    monkeypatch.setattr(
        player, "_world_registry", lambda _: sim.WorldRegistry(participants={"desk": sim.function_adapter(target)})
    )
    spec = _scenario(
        [
            {
                "send": {
                    "sender": "world",
                    "recipient": "first",
                    "channel": "sms",
                    "kind": "event",
                    "content": "first-only",
                }
            },
            {
                "send": {
                    "sender": "world",
                    "recipient": "second",
                    "channel": "sms",
                    "kind": "event",
                    "content": "second-only",
                }
            },
            {"send": {"sender": "desk", "recipient": "first", "channel": "sms", "content": "fixed acknowledgement"}},
            {"reply": {"sender": "first", "recipient": "desk", "channel": "sms"}},
            {"reply": {"sender": "desk", "recipient": "first", "channel": "sms"}},
            {"reply": {"sender": "second", "recipient": "desk", "channel": "sms"}},
            {"reply": {"sender": "desk", "recipient": "second", "channel": "sms"}},
        ],
        participants={
            "first": {"type": "simulated_user", "goal": "First goal", "facts": {"order": 1}, "channels": ["sms"]},
            "second": {"type": "simulated_user", "goal": "Second goal", "facts": {"order": 2}, "channels": ["sms"]},
            "desk": {"type": "target", "registration": "desk", "channels": ["sms"]},
        },
        checks=[{"type": "tool_called", "tool": "lookup"}],
    )
    grade = await play_and_judge(spec, TARGET)
    assert grade.status is sim.ScenarioStatus.PASS
    assert seen == {
        "First goal": ({"order": 1}, ["first-only", "fixed acknowledgement"]),
        "Second goal": ({"order": 2}, ["second-only"]),
    }
    assert [(input.participant, input.channel, input.last_new_user_message_str()) for input in target_inputs] == [
        ("desk", "sms", "First goal"),
        ("desk", "sms", "Second goal"),
    ]
    assert target_inputs[0].thread_id == target_inputs[1].thread_id
    assert [message["content"] for message in target_inputs[0].messages] == ["fixed acknowledgement", "First goal"]
    assert grade.transcript is not None
    assert [call.participant for call in grade.result.target_calls] == ["desk", "desk"]
    assert grade.transcript.target_calls == grade.result.target_calls
    assert grade.transcript.injected == [2]
    assert grade.transcript.to_state().tool_calls("lookup").first.participant == "desk"


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([{"reply": {"sender": "agent", "recipient": "user", "channel": "sms"}}], "has no channel"),
        ([{"reply": {"sender": "agent", "recipient": "agent"}}], "must be different"),
        ([{"wait_job": {"name": "order", "timeout": 1}}], "before starting"),
        ([{"collect_job": {"name": "order", "snapshot": "result"}}], "before waiting"),
        ([{"start_job": {"name": "order", "job": "start"}}] * 2, "more than once"),
    ],
)
def test_invalid_declarative_steps_are_rejected(steps: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _scenario(steps)
