import asyncio
import json
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from agno.models.base import Model
from agno.models.message import MessageReferences
from agno.models.response import ToolExecution

import simulhausen as sim
from simulhausen import (
    AgentAdapter,
    AgentInput,
    AgentTurn,
    CriterionStatus,
    CriterionVerdict,
    JudgeAgent,
    JudgeScore,
    JudgeVerdict,
    ScenarioResult,
    ScenarioState,
    ScenarioStatus,
    UserSimulatorAgent,
    UserTurn,
    collector,
)
from simulhausen._cache import ScenarioContext, current_context
from simulhausen.exceptions import SimulationStructuredOutputError
from simulhausen.reporting import to_json
from simulhausen.script import ScriptStep

type Round = CriterionStatus | list[CriterionStatus]


class ScriptedUser(UserSimulatorAgent):
    """Replays the given turns (plain strings are ordinary messages), then invents "user message N"."""

    def __init__(self, *turns: UserTurn | str, **options: Any) -> None:
        super().__init__(**options)
        self.turns = [UserTurn(message=t, goal_achieved=False) if isinstance(t, str) else t for t in turns]
        self.transcript_sizes: list[int] = []

    async def next_turn(self, state: ScenarioState) -> UserTurn:
        self.transcript_sizes.append(len(state.messages))
        if self.turns:
            return self.turns.pop(0)
        return UserTurn(message=f"user message {len(self.transcript_sizes)}", goal_achieved=False)


class ReplyAdapter(AgentAdapter):
    """Answers with the given replies, then "agent reply N", and remembers every input."""

    def __init__(self, *replies: str | AgentTurn, delay: float = 0.0) -> None:
        self.replies = list(replies)
        self.delay = delay
        self.inputs: list[AgentInput] = []

    async def call(self, input: AgentInput) -> str | AgentTurn:
        self.inputs.append(input)
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.replies.pop(0) if self.replies else f"agent reply {len(self.inputs)}"


@dataclass
class JudgeCall:
    criteria: list[str]
    additional_context: str | None
    transcript_size: int


class FakeJudge(JudgeAgent):
    """A judge that answers from a script instead of a model.

    ``rounds`` holds one entry per ``judge`` call (the last repeats): a status for
    all criteria, or one status per criterion. ``decisions`` and ``grades`` do the
    same for ``decide`` and ``score``.
    """

    def __init__(
        self,
        criteria: Sequence[str] = ("is polite",),
        *,
        rounds: Sequence[Round] = ("passed",),
        decisions: Sequence[bool] = (False,),
        grades: Sequence[JudgeScore | None] = (None,),
        summary: str = "judge summary",
        **options: Any,
    ) -> None:
        super().__init__(criteria, **options)
        self.rounds = list(rounds)
        self.decisions = list(decisions)
        self.grades = list(grades)
        self.summary = summary
        self.judge_calls: list[JudgeCall] = []
        self.decide_sizes: list[int] = []
        self.score_calls = 0

    @staticmethod
    def _next[T](queue: list[T]) -> T:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    async def judge(
        self,
        state: ScenarioState,
        criteria: Sequence[str] | None = None,
        *,
        additional_context: str | None = None,
    ) -> JudgeVerdict:
        used = list(self.criteria if criteria is None else criteria)
        self.judge_calls.append(JudgeCall(used, additional_context, len(state.messages)))
        spec = self._next(self.rounds)
        statuses = list(spec) if isinstance(spec, list) else [spec] * len(used)
        verdicts = [
            CriterionVerdict(criterion=c, reasoning=f"{s} reasoning", status=s)
            for c, s in zip(used, statuses, strict=True)
        ]
        return JudgeVerdict(verdicts=verdicts, summary=self.summary)

    async def decide(self, state: ScenarioState) -> bool:
        self.decide_sizes.append(len(state.messages))
        return self._next(self.decisions)

    async def score(self, state: ScenarioState) -> JudgeScore | None:
        self.score_calls += 1
        return self._next(self.grades)


async def play(*agents: object, script: Sequence[ScriptStep] | None = None, **kwargs: Any) -> ScenarioResult:
    return await sim.run("scenario", "A user tests the agent.", list(agents), script, **kwargs)


def _verdict_pairs(result: ScenarioResult) -> list[tuple[str, str]]:
    return [(v.criterion, v.status) for v in result.verdicts]


def _roles(result: ScenarioResult) -> list[str]:
    return [m["role"] for m in result.messages]


async def test_named_check_survives_rejudging_and_success_step() -> None:
    def reject_reply(state: ScenarioState) -> None:
        assert state.last_agent_message_str() == "approved", "expected approval"

    result = await play(
        ReplyAdapter(),
        FakeJudge(),
        script=[
            sim.agent("denied"),
            sim.judge(),
            sim.check("Approves the request", reject_reply),
            sim.judge(),
            sim.succeed(),
        ],
    )

    assert result.status == ScenarioStatus.FAIL
    assert len(result.judge_calls) == 2
    assert _verdict_pairs(result) == [("is polite", "passed"), ("Approves the request", "failed")]


async def test_named_check_rejects_non_none_results() -> None:
    with pytest.raises(TypeError, match=r"Returns false.*must return None"):
        await play(ReplyAdapter(), script=[sim.check("Returns false", lambda _: False)])  # ty: ignore[invalid-argument-type]


async def test_named_checks_reject_duplicate_names() -> None:
    def valid_reply(state: ScenarioState) -> None:
        assert state.last_agent_message_str() == "approved"

    check = sim.check("Returns approval", valid_reply)
    with pytest.raises(ValueError, match="Duplicate check name 'Returns approval'"):
        await play(ReplyAdapter(), script=[sim.agent("approved"), check, check])


# -- auto mode and proceed ----------------------------------------------------


async def test_auto_mode_proceeds_until_max_turns_then_judges(caplog: pytest.LogCaptureFixture) -> None:
    adapter, user, judge = ReplyAdapter(), ScriptedUser(), FakeJudge()

    with caplog.at_level(logging.WARNING, logger="simulhausen.runner"):
        result = await play(adapter, user, judge, max_turns=3)

    assert result.success
    assert result.turns == 3
    assert _roles(result) == ["user", "assistant"] * 3
    assert result.messages[0]["content"] == "user message 1"
    assert len(judge.judge_calls) == 1
    assert judge.judge_calls[0].transcript_size == 6
    assert _verdict_pairs(result) == [("is polite", "passed")]
    assert result.reasoning == "judge summary"
    assert caplog.records == []


async def test_auto_mode_without_a_judge_passes_without_verdicts() -> None:
    result = await play(ReplyAdapter(), ScriptedUser(), max_turns=2)

    assert result.success
    assert result.verdicts == []
    assert result.turns == 2


async def test_proceed_with_turns_stops_early() -> None:
    adapter = ReplyAdapter()

    result = await play(adapter, ScriptedUser(), script=[sim.proceed(turns=2)], max_turns=10)

    assert result.turns == 2
    assert len(adapter.inputs) == 2


async def test_proceed_stops_at_max_turns_across_scripted_turns() -> None:
    result = await play(
        ReplyAdapter(),
        ScriptedUser(),
        script=[sim.user("opening"), sim.agent(), sim.proceed(turns=5)],
        max_turns=3,
    )

    assert result.turns == 3
    assert result.messages[0]["content"] == "opening"


async def test_two_proceed_steps_share_the_turn_budget() -> None:
    result = await play(
        ReplyAdapter(), ScriptedUser(), script=[sim.proceed(turns=2), sim.proceed(turns=2)], max_turns=3
    )

    assert result.turns == 3


async def test_proceed_stops_when_the_goal_is_achieved_after_an_agent_turn() -> None:
    adapter = ReplyAdapter()
    user = ScriptedUser("order status?", UserTurn(message="", goal_achieved=True))
    judge = FakeJudge()

    result = await play(adapter, user, judge, max_turns=10)

    assert result.turns == 1
    assert len(adapter.inputs) == 1
    assert result.success
    assert len(judge.judge_calls) == 1, "the dialogue is judged as it stands"


async def test_goal_achieved_is_ignored_before_the_first_agent_turn() -> None:
    adapter = ReplyAdapter()
    user = ScriptedUser(UserTurn(message="one and done", goal_achieved=True))

    result = await play(adapter, user, max_turns=10, script=[sim.proceed(turns=1)])

    assert result.turns == 1
    assert result.messages[0]["content"] == "one and done"


async def test_empty_user_turn_is_a_harness_failure() -> None:
    user = ScriptedUser(UserTurn(message="", goal_achieved=False))

    with pytest.raises(sim.SimulationHarnessError, match="empty message"):
        await play(ReplyAdapter(), user)

    assert collector.records[0].result.status is ScenarioStatus.WARN


async def test_proceed_stops_when_the_judge_concludes() -> None:
    grade = JudgeScore(value=1.0, raw_score=10, threshold=7, passed=True)
    judge = FakeJudge(decisions=[False, True], grades=[grade])

    result = await play(ReplyAdapter(), ScriptedUser(), judge, max_turns=10)

    assert result.turns == 2
    assert judge.decide_sizes == [2, 4]
    assert len(judge.judge_calls) == 1, "a conclusion is judged once, not again at the end"
    assert judge.score_calls == 1
    assert result.judge_score == grade
    assert result.success


async def test_judge_conclusion_waits_for_min_turns() -> None:
    judge = FakeJudge(decisions=[True])

    result = await play(ReplyAdapter(), ScriptedUser(), judge, max_turns=10, min_turns=3)

    assert result.turns == 3
    assert judge.decide_sizes == [6]


async def test_min_turns_comes_from_the_config() -> None:
    sim.configure(min_turns=2)
    judge = FakeJudge(decisions=[True])

    result = await play(ReplyAdapter(), ScriptedUser(), judge)

    assert result.turns == 2


async def test_a_judge_without_criteria_is_never_asked_to_decide() -> None:
    judge = FakeJudge(criteria=(), decisions=[True])

    result = await play(ReplyAdapter(), ScriptedUser(), judge, max_turns=2)

    assert result.turns == 2
    assert judge.decide_sizes == []
    assert judge.judge_calls == []


async def test_inconclusive_conclusion_continues_while_turns_remain() -> None:
    judge = FakeJudge(rounds=["inconclusive", "passed"], decisions=[True])

    result = await play(ReplyAdapter(), ScriptedUser(), judge, max_turns=5)

    assert result.turns == 2
    assert [call.transcript_size for call in judge.judge_calls] == [2, 4]
    assert _verdict_pairs(result) == [("is polite", "passed")]
    assert result.status is ScenarioStatus.PASS


async def test_inconclusive_conclusion_is_final_on_the_last_turn() -> None:
    judge = FakeJudge(rounds=["inconclusive"], decisions=[True])

    result = await play(ReplyAdapter(), ScriptedUser(), judge, max_turns=2)

    assert result.turns == 2
    assert len(judge.judge_calls) == 2
    assert _verdict_pairs(result) == [("is polite", "inconclusive")]
    assert not result.success
    assert result.status is ScenarioStatus.WARN


async def test_proceed_callbacks_see_every_step_and_turn() -> None:
    steps: list[str] = []
    turns: list[int] = []

    def on_step(state: ScenarioState) -> None:
        steps.append(state.last_message()["role"])

    async def on_turn(state: ScenarioState) -> None:
        await asyncio.sleep(0)
        turns.append(state.current_turn)

    await play(ReplyAdapter(), ScriptedUser(), script=[sim.proceed(2, on_step=on_step, on_turn=on_turn)])

    assert steps == ["user", "assistant", "user", "assistant"]
    assert turns == [1, 2]


async def test_async_on_step_is_awaited() -> None:
    seen: list[int] = []

    async def on_step(state: ScenarioState) -> None:
        await asyncio.sleep(0)
        seen.append(len(state.messages))

    await play(ReplyAdapter(), ScriptedUser(), script=[sim.proceed(1, on_step=on_step)])

    assert seen == [1, 2]


# -- script steps -------------------------------------------------------------


async def test_message_and_fixed_agent_reply_do_not_call_the_adapter() -> None:
    adapter = ReplyAdapter()

    result = await play(
        adapter,
        script=[
            sim.message("user", "earlier question"),
            sim.message("assistant", "earlier answer"),
            sim.user("now"),
            sim.agent("fixed"),
        ],
    )

    assert adapter.inputs == []
    assert [m["content"] for m in result.messages] == ["earlier question", "earlier answer", "now", "fixed"]
    assert result.turns == 1, "only agent() steps count as turns, message() does not"


async def test_adapter_input_carries_the_thread_state_and_new_messages_only() -> None:
    adapter = ReplyAdapter()

    await play(
        adapter,
        script=[
            sim.message("user", "context"),
            sim.user("first"),
            sim.agent(),
            sim.user("second"),
            sim.user("third"),
            sim.agent(),
        ],
    )

    first, second = adapter.inputs
    assert [m["content"] for m in first.new_messages] == ["context", "first"]
    assert [m["content"] for m in second.new_messages] == ["second", "third"]
    assert [m["content"] for m in second.messages] == [
        "context",
        "first",
        "agent reply 1",
        "second",
        "third",
    ]
    assert first.thread_id == second.thread_id
    assert first.scenario_state is second.scenario_state
    assert first.scenario_state is not None
    assert first.scenario_state.thread_id == first.thread_id
    assert first.scenario_state.name == "scenario"
    assert first.last_new_user_message_str() == "first"
    assert second.last_new_user_message_str() == "third"


async def test_a_fixed_reply_counts_as_the_agent_having_spoken() -> None:
    adapter = ReplyAdapter()

    await play(adapter, script=[sim.user("a"), sim.agent("fixed"), sim.user("b"), sim.agent()])

    assert [m["content"] for m in adapter.inputs[0].new_messages] == ["b"]


async def test_each_run_gets_its_own_thread() -> None:
    first, second = ReplyAdapter(), ReplyAdapter()

    await play(first, script=[sim.user("a"), sim.agent()])
    await play(second, script=[sim.user("a"), sim.agent()])

    assert first.inputs[0].thread_id != second.inputs[0].thread_id


async def test_user_step_without_text_asks_the_simulator() -> None:
    user = ScriptedUser("written by the simulator")

    result = await play(ReplyAdapter(), user, script=[sim.user(), sim.agent()])

    assert result.messages[0]["content"] == "written by the simulator"


async def test_user_step_without_text_and_without_a_simulator_needs_a_model() -> None:
    with pytest.raises(RuntimeError, match="no simulation model configured"):
        await play(ReplyAdapter(), script=[sim.user(), sim.agent()])

    assert collector.records[0].result.failure_reason is not None
    assert collector.records[0].result.failure_reason.startswith("runtime error: RuntimeError(")


async def test_adapter_replies_become_turns_with_tools_and_references() -> None:
    lookup = ToolExecution(tool_name="lookup")
    failed = ToolExecution(tool_name="refund", tool_call_error=True)
    refs = MessageReferences(query="q", references=["policy"])
    adapter = ReplyAdapter("plain text", AgentTurn(content="rich", tools=[lookup, failed], references=[refs]))
    seen: list[ScenarioState] = []

    result = await play(
        adapter,
        script=[sim.user("a"), sim.agent(), sim.user("b"), sim.agent(), seen.append],
    )

    assert [m["content"] for m in result.messages if m["role"] == "assistant"] == ["plain text", "rich"]
    assert result.tool_calls == ["lookup"]
    assert seen[0].references == [refs]
    assert seen[0].tool_executions == [lookup, failed]


async def test_state_callbacks_run_in_order_sync_and_async() -> None:
    order: list[str] = []

    def sync_step(state: ScenarioState) -> None:
        order.append(f"sync:{len(state.messages)}")

    async def async_step(state: ScenarioState) -> None:
        await asyncio.sleep(0)
        order.append(f"async:{len(state.messages)}")

    await play(ReplyAdapter(), script=[sim.user("a"), sync_step, sim.agent(), async_step])

    assert order == ["sync:1", "async:2"]


async def test_unknown_step_is_a_runtime_error() -> None:
    with pytest.raises(TypeError, match="unknown script step: 42"):
        await play(ReplyAdapter(), script=[cast("ScriptStep", 42)])

    assert collector.records[0].result.failure_reason == "runtime error: TypeError('unknown script step: 42')"


# -- succeed, fail ------------------------------------------------------------


async def test_succeed_ends_the_run_early_and_skips_the_judge() -> None:
    judge = FakeJudge()
    later: list[str] = []

    result = await play(
        ReplyAdapter(),
        judge,
        script=[sim.user("hi"), sim.agent(), sim.succeed("the agent answered"), lambda state: later.append("ran")],
    )

    assert result.success
    assert result.reasoning == "the agent answered"
    assert result.failure_reason is None
    assert later == []
    assert judge.judge_calls == []


async def test_fail_ends_the_run_early_with_a_reason() -> None:
    judge = FakeJudge()

    result = await play(
        ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent(), sim.fail("wrong tool"), sim.agent()]
    )

    assert not result.success
    assert result.status is ScenarioStatus.FAIL
    assert result.failure_reason == "fail(): wrong tool"
    assert result.reasoning == "wrong tool"
    assert result.turns == 1
    assert judge.judge_calls == []
    assert "reason: fail(): wrong tool" in result.failure_summary()


async def test_fail_without_reasoning() -> None:
    result = await play(ReplyAdapter(), script=[sim.fail()])

    assert result.failure_reason == "fail() step"
    assert result.reasoning is None


async def test_a_failed_checkpoint_ends_the_run_before_a_later_succeed() -> None:
    judge = FakeJudge(criteria=(), rounds=["failed"])

    result = await play(ReplyAdapter(), judge, script=[sim.judge(["c"]), sim.succeed()])

    assert not result.success


# -- judge steps --------------------------------------------------------------


async def test_passing_checkpoint_lets_the_script_continue() -> None:
    judge = FakeJudge(criteria=(), rounds=["passed"])
    later: list[str] = []

    result = await play(
        ReplyAdapter(),
        judge,
        script=[
            sim.user("hi"),
            sim.agent(),
            sim.judge(["is polite"], additional_context="db: ok"),
            lambda s: later.append("ran"),
        ],
    )

    assert later == ["ran"]
    assert result.success
    assert _verdict_pairs(result) == [("is polite", "passed")]
    assert judge.judge_calls == [JudgeCall(["is polite"], "db: ok", 2)]
    assert result.judge_score is None


async def test_failing_checkpoint_ends_the_run() -> None:
    judge = FakeJudge(criteria=("final criterion",), rounds=["failed"], summary="not polite")
    later: list[str] = []

    result = await play(
        ReplyAdapter(),
        judge,
        script=[sim.user("hi"), sim.agent(), sim.judge(["is polite"]), lambda s: later.append("ran"), sim.agent()],
    )

    assert later == []
    assert not result.success
    assert result.status is ScenarioStatus.FAIL
    assert result.reasoning == "not polite"
    assert result.failure_reason is None
    assert result.turns == 1
    assert _verdict_pairs(result) == [("is polite", "failed")]
    assert len(judge.judge_calls) == 1, "no final judging after a failed checkpoint"


async def test_inconclusive_checkpoint_also_ends_the_run_as_unverified() -> None:
    judge = FakeJudge(criteria=(), rounds=["inconclusive"])

    result = await play(
        ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent(), sim.judge(["c"]), sim.fail("not reached")]
    )

    assert result.status is ScenarioStatus.WARN
    assert result.failure_reason is None


async def test_checkpoint_without_a_judge_agent_builds_a_default_one(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    async def judge(
        self: JudgeAgent, state: ScenarioState, criteria: Sequence[str] | None = None, **_: Any
    ) -> JudgeVerdict:
        calls.append(list(criteria or []))
        return JudgeVerdict(verdicts=[CriterionVerdict(criterion="c", reasoning="r", status="passed")], summary="s")

    monkeypatch.setattr(JudgeAgent, "judge", judge)

    result = await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent(), sim.judge(["c"])])

    assert calls == [["c"]]
    assert result.success


async def test_checkpoint_without_a_judge_agent_or_model_explains_what_to_configure() -> None:
    with pytest.raises(RuntimeError, match="no simulation model configured"):
        await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent(), sim.judge(["c"])])

    assert collector.records[0].result.failure_reason is not None
    assert collector.records[0].result.failure_reason.startswith("runtime error:")


async def test_final_judge_step_runs_the_judges_own_criteria_and_the_score() -> None:
    grade = JudgeScore(value=1.0, raw_score=10, threshold=7, passed=True)
    judge = FakeJudge(["a", "b"], rounds=[["passed", "failed"]], grades=[grade])

    result = await play(
        ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent(), sim.judge(additional_context="rows: 3")]
    )

    assert judge.judge_calls == [JudgeCall(["a", "b"], "rows: 3", 2)]
    assert _verdict_pairs(result) == [("a", "passed"), ("b", "failed")]
    assert result.judge_score == grade
    assert not result.success


async def test_steps_after_a_final_judge_still_run_and_do_not_trigger_a_second_verdict() -> None:
    judge = FakeJudge()
    later: list[str] = []

    result = await play(
        ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent(), sim.judge(), lambda s: later.append("ran")]
    )

    assert later == ["ran"]
    assert len(judge.judge_calls) == 1
    assert len(result.verdicts) == 1


async def test_implicit_final_judge_at_the_end_of_the_script() -> None:
    judge = FakeJudge(grades=[JudgeScore(value=0.1, raw_score=2, threshold=7, passed=False)])

    result = await play(ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent()])

    assert len(judge.judge_calls) == 1
    assert result.reasoning == "judge summary"
    assert not result.success, "a judge score below the threshold fails the scenario"
    assert result.failure_reason is None
    assert result.status is ScenarioStatus.FAIL
    assert "judge score 2/10 below 7" in result.failure_summary()


async def test_no_implicit_judge_without_criteria() -> None:
    judge = FakeJudge(criteria=())

    result = await play(ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent()])

    assert judge.judge_calls == []
    assert result.success


@pytest.mark.parametrize("with_judge", [True, False])
async def test_final_judge_step_needs_criteria(with_judge: bool) -> None:
    agents: list[object] = [ReplyAdapter()]
    if with_judge:
        agents.append(JudgeAgent())

    with pytest.raises(ValueError, match="has a final judge\\(\\) step, but the JudgeAgent has no criteria"):
        await play(*agents, script=[sim.user("hi"), sim.agent(), sim.judge()])

    assert collector.records[0].result.failure_reason is not None
    assert collector.records[0].result.failure_reason.startswith("runtime error: ValueError(")


async def test_failed_verdict_fails_the_scenario() -> None:
    result = await play(ReplyAdapter(), FakeJudge(rounds=["failed"]), script=[sim.user("hi"), sim.agent()])

    assert not result.success
    assert result.status is ScenarioStatus.FAIL
    assert result.failure_summary().endswith("criterion failed: is polite (failed reasoning)")


async def test_a_passing_score_keeps_the_scenario_green() -> None:
    judge = FakeJudge(grades=[JudgeScore(value=1.0, raw_score=9, threshold=7, passed=True)])

    assert (await play(ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent()])).success


# -- final verdict replacement ------------------------------------------------


async def test_judge_step_after_a_proceed_conclusion_does_not_duplicate_verdicts() -> None:
    judge = FakeJudge(["a", "b"], decisions=[True])

    result = await play(ReplyAdapter(), ScriptedUser(), judge, script=[sim.proceed(), sim.judge()])

    assert [v.criterion for v in result.verdicts] == ["a", "b"]
    assert result.turns == 1


async def test_judging_again_after_more_dialogue_keeps_only_the_latest_final_verdicts() -> None:
    judge = FakeJudge(rounds=["failed", "passed"])

    result = await play(
        ReplyAdapter(),
        judge,
        script=[sim.user("one"), sim.agent(), sim.judge(), sim.user("two"), sim.agent()],
    )

    assert [call.transcript_size for call in judge.judge_calls] == [2, 4]
    assert _verdict_pairs(result) == [("is polite", "passed")]
    assert result.success, "the earlier failed verdict no longer counts"


async def test_explicit_judge_step_twice_replaces_the_verdicts() -> None:
    judge = FakeJudge(rounds=["failed", "passed"])

    result = await play(ReplyAdapter(), judge, script=[sim.user("a"), sim.agent(), sim.judge(), sim.judge()])

    assert len(judge.judge_calls) == 2
    assert _verdict_pairs(result) == [("is polite", "passed")]
    assert result.reasoning == "judge summary"


async def test_dialogue_after_a_proceed_conclusion_is_judged_again_at_the_end() -> None:
    judge = FakeJudge(rounds=["failed", "passed"], decisions=[True])

    result = await play(
        ReplyAdapter(), ScriptedUser(), judge, script=[sim.proceed(), sim.user("one more thing"), sim.agent()]
    )

    assert [call.transcript_size for call in judge.judge_calls] == [2, 4]
    assert _verdict_pairs(result) == [("is polite", "passed")]


async def test_a_judge_step_at_the_end_is_not_repeated_by_the_implicit_judge() -> None:
    judge = FakeJudge()

    await play(ReplyAdapter(), judge, script=[sim.user("a"), sim.agent(), sim.judge()])

    assert len(judge.judge_calls) == 1


async def test_checkpoint_and_final_verdicts_are_both_reported() -> None:
    judge = FakeJudge(["final criterion"], rounds=["passed"])

    result = await play(
        ReplyAdapter(),
        judge,
        script=[
            sim.user("a"),
            sim.agent(),
            sim.judge(["checkpoint criterion"]),
            sim.user("b"),
            sim.agent(),
            sim.judge(),
        ],
    )

    assert _verdict_pairs(result) == [("checkpoint criterion", "passed"), ("final criterion", "passed")]
    assert result.success


async def test_checkpoints_accumulate_while_the_final_verdict_is_replaced() -> None:
    judge = FakeJudge(["final"], rounds=["passed"])

    result = await play(
        ReplyAdapter(),
        judge,
        script=[
            sim.user("a"),
            sim.agent(),
            sim.judge(["first checkpoint"]),
            sim.judge(),
            sim.user("b"),
            sim.agent(),
            sim.judge(["second checkpoint"]),
        ],
    )

    assert [v.criterion for v in result.verdicts] == ["first checkpoint", "second checkpoint", "final"]


async def test_a_replaced_final_verdict_also_replaces_the_score() -> None:
    judge = FakeJudge(grades=[JudgeScore(value=0.0, raw_score=1, threshold=7, passed=False), None])

    result = await play(
        ReplyAdapter(), judge, script=[sim.user("a"), sim.agent(), sim.judge(), sim.user("b"), sim.agent()]
    )

    assert judge.score_calls == 2
    assert result.judge_score is None
    assert result.success


# -- errors -------------------------------------------------------------------


async def test_assertion_in_a_callable_is_recorded_and_reraised() -> None:
    def check(state: ScenarioState) -> None:
        assert state.has_tool_call("refund"), "the refund tool was never called"

    with pytest.raises(AssertionError, match="refund tool"):
        await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent(), check])

    result = collector.records[0].result
    assert result.status is ScenarioStatus.FAIL
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("assertion in script: the refund tool was never called")
    assert not result.harness_error
    assert result.turns == 1


async def test_assertion_in_an_async_callable_is_recorded_and_reraised() -> None:
    async def check(state: ScenarioState) -> None:
        await asyncio.sleep(0)
        raise AssertionError("async check failed")

    with pytest.raises(AssertionError):
        await play(ReplyAdapter(), script=[check])

    assert collector.records[0].result.failure_reason == "assertion in script: async check failed"


async def test_assertion_in_a_proceed_callback_is_recorded_and_reraised() -> None:
    def on_turn(state: ScenarioState) -> None:
        raise AssertionError("too chatty")

    with pytest.raises(AssertionError):
        await play(ReplyAdapter(), ScriptedUser(), script=[sim.proceed(on_turn=on_turn)])

    assert collector.records[0].result.failure_reason == "assertion in script: too chatty"


@pytest.mark.parametrize("error", [sim.SimulationBackendError("504"), sim.SimulationStructuredOutputError("no schema")])
async def test_harness_errors_are_recorded_as_warn_and_reraised(
    error: sim.SimulationHarnessError, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(AgentAdapter):
        async def call(self, input: AgentInput) -> str:
            raise error

    with caplog.at_level(logging.WARNING, logger="simulhausen.runner"), pytest.raises(sim.SimulationHarnessError):
        await play(Broken(), script=[sim.user("hi"), sim.agent()])

    result = collector.records[0].result
    assert result.status is ScenarioStatus.WARN
    assert result.harness_error
    assert result.failure_reason == f"harness failure: {error!r}"
    assert not result.success
    assert result.failure_summary().startswith("scenario 'scenario' did not finish: harness failure")
    assert any("harness failure" in message for message in caplog.messages)


async def test_simulator_failure_is_a_harness_warning() -> None:
    class Mute(UserSimulatorAgent):
        async def next_turn(self, state: ScenarioState) -> UserTurn:
            raise sim.SimulationStructuredOutputError("the model answered in prose")

    with pytest.raises(sim.SimulationStructuredOutputError):
        await play(ReplyAdapter(), Mute(), script=[sim.user(), sim.agent()])

    assert collector.records[0].result.status is ScenarioStatus.WARN


async def test_a_score_agno_cannot_read_is_a_harness_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    class ErrorText:
        """The agno Agent inside JudgeScorer, answering with the error text arun returns for a failed model call."""

        def __init__(self, **kwargs: Any) -> None:
            pass

        async def arun(self, prompt: str, **kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(content="Error code: 502 - Bad Gateway")

    class ScoringJudge(FakeJudge):
        async def score(self, state: ScenarioState) -> JudgeScore | None:
            return await JudgeAgent.score(self, state)

    monkeypatch.setattr("agno.scorer.judge.Agent", ErrorText)
    judge = ScoringJudge(model=cast("Model", object()), score_threshold=7)

    with pytest.raises(sim.SimulationStructuredOutputError):
        await play(ReplyAdapter(), judge, script=[sim.user("hi"), sim.agent(), sim.judge()])

    # Not a "runtime error" FAIL: the judge's grader broke, not the agent.
    assert collector.records[0].result.status is ScenarioStatus.WARN


async def test_generic_exception_is_recorded_as_a_runtime_error_and_reraised(caplog: pytest.LogCaptureFixture) -> None:
    class Boom(AgentAdapter):
        async def call(self, input: AgentInput) -> str:
            raise KeyError("boom")

    with caplog.at_level(logging.ERROR, logger="simulhausen.runner"), pytest.raises(KeyError):
        await play(Boom(), script=[sim.user("hi"), sim.agent()])

    result = collector.records[0].result
    assert result.status is ScenarioStatus.FAIL
    assert result.failure_reason == "runtime error: KeyError('boom')"
    assert not result.harness_error
    assert caplog.records[-1].exc_info is not None
    assert "scenario run failed" in caplog.records[-1].message


async def test_agent_time_is_counted_even_when_the_adapter_raises() -> None:
    class Slow(AgentAdapter):
        async def call(self, input: AgentInput) -> str:
            await asyncio.sleep(0.01)
            raise RuntimeError("late")

    with pytest.raises(RuntimeError):
        await play(Slow(), script=[sim.user("hi"), sim.agent()])

    result = collector.records[0].result
    assert result.agent_time > 0
    assert [call.outcome for call in result.target_calls] == ["error"]
    assert result.target_calls[0].elapsed_ns / 1e9 == result.agent_time


@pytest.mark.parametrize(
    "agents", [[], [FakeJudge()], [ReplyAdapter(), ReplyAdapter()]], ids=["none", "judge only", "two"]
)
async def test_exactly_one_adapter_is_required(agents: list[object]) -> None:
    with pytest.raises(ValueError, match="exactly one AgentAdapter"):
        await play(*agents)

    assert collector.records == []


async def test_non_positive_turn_limits_are_rejected() -> None:
    with pytest.raises(ValueError, match="max_turns must be at least 1"):
        await sim.run("limits", "desc", [ReplyAdapter()], script=[sim.user("hi")], max_turns=0)
    with pytest.raises(ValueError, match="min_turns must be at least 1"):
        await sim.run("limits", "desc", [ReplyAdapter()], script=[sim.user("hi")], min_turns=-1)

    assert collector.records == []


async def test_function_adapter_works_as_the_agent_under_test() -> None:
    result = await play(
        sim.function_adapter(lambda agent_input: f"echo {agent_input.last_new_user_message_str()}"),
        script=[sim.user("ping"), sim.agent()],
    )

    assert result.messages[1]["content"] == "echo ping"


# -- unused simulator warning -------------------------------------------------


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and r.name == "simulhausen.runner"]


async def test_warns_when_every_user_message_is_fixed_text(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="simulhausen.runner"):
        await play(ReplyAdapter(), UserSimulatorAgent(), script=[sim.user("hi"), sim.agent()])

    [warning] = _warnings(caplog)
    assert warning.startswith("[scenario] UserSimulatorAgent is never called")


@pytest.mark.parametrize(
    "script",
    [
        [sim.user("hi"), sim.agent(), sim.user(), sim.agent()],
        [sim.user("hi"), sim.agent(), sim.proceed(1)],
        None,
    ],
    ids=["user()", "proceed()", "auto mode"],
)
async def test_no_warning_when_the_simulator_is_used(
    caplog: pytest.LogCaptureFixture, script: list[ScriptStep] | None
) -> None:
    with caplog.at_level(logging.WARNING, logger="simulhausen.runner"):
        await play(ReplyAdapter(), ScriptedUser(), script=script, max_turns=3)

    assert _warnings(caplog) == []


async def test_no_warning_without_a_simulator(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="simulhausen.runner"):
        await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent()])

    assert _warnings(caplog) == []


# -- debug mode ---------------------------------------------------------------


class Keyboard:
    def __init__(self, *lines: str) -> None:
        self.lines = list(lines)
        self.prompts: list[str] = []

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        return self.lines.pop(0)


async def test_debug_user_step_takes_typed_text_and_falls_back_to_the_simulator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keyboard = Keyboard("  typed question  ", "")
    monkeypatch.setattr("builtins.input", keyboard)
    user = ScriptedUser("simulated follow-up")

    result = await play(ReplyAdapter(), user, script=[sim.user(), sim.agent(), sim.user(), sim.agent()], debug=True)

    assert [m["content"] for m in result.messages if m["role"] == "user"] == ["typed question", "simulated follow-up"]
    assert "(dialogue start)" in keyboard.prompts[0]
    assert "agent: agent reply 1" in keyboard.prompts[1]
    assert "Enter = simulator" in keyboard.prompts[1]
    assert user.transcript_sizes == [2], "the simulator is not asked when the user typed"


async def test_debug_proceed_takes_typed_text_and_falls_back_to_the_simulator(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", Keyboard("typed", "   "))
    user = ScriptedUser("simulated")

    result = await play(ReplyAdapter(), user, script=[sim.proceed(turns=2)], debug=True)

    assert [m["content"] for m in result.messages if m["role"] == "user"] == ["typed", "simulated"]
    assert user.transcript_sizes == [2]


async def test_debug_comes_from_the_config_and_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    sim.configure(debug=True)
    keyboard = Keyboard("from the keyboard")
    monkeypatch.setattr("builtins.input", keyboard)

    result = await play(ReplyAdapter(), ScriptedUser(), script=[sim.user(), sim.agent()])
    assert result.messages[0]["content"] == "from the keyboard"

    monkeypatch.setattr("builtins.input", Keyboard())
    result = await play(ReplyAdapter(), ScriptedUser("simulated"), script=[sim.user(), sim.agent()], debug=False)
    assert result.messages[0]["content"] == "simulated"


# -- config fallbacks, timing, collector, logging ----------------------------


async def test_max_turns_comes_from_the_config_unless_overridden() -> None:
    sim.configure(max_turns=2)

    assert (await play(ReplyAdapter(), ScriptedUser())).turns == 2
    assert (await play(ReplyAdapter(), ScriptedUser(), max_turns=1)).turns == 1


async def test_timings_are_populated() -> None:
    result = await play(ReplyAdapter(delay=0.02), script=[sim.user("hi"), sim.agent()])

    assert result.agent_time >= 0.015
    assert result.total_time >= result.agent_time


async def test_target_call_intervals_are_exact_and_exclude_time_between_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = 0

    class TimedTarget(AgentAdapter):
        async def call(self, input: AgentInput) -> str:
            nonlocal clock
            clock += 1_234_567
            return "OK"

    def pause(state: ScenarioState) -> None:
        nonlocal clock
        clock += 987_654_321

    monkeypatch.setattr(time, "perf_counter_ns", lambda: clock)
    result = await play(
        TimedTarget(),
        script=[sim.user("one"), sim.agent(), pause, sim.agent("injected"), sim.user("two"), sim.agent()],
    )
    assert [call.elapsed_ns for call in result.target_calls] == [1_234_567, 1_234_567]
    assert all(call.participant == "agent" and call.outcome == "reply" for call in result.target_calls)
    assert result.agent_time == pytest.approx(0.002469134)
    assert result.target_measurement_id == result.attempt_id
    raw = json.loads(to_json(collector.records))["scenarios"][0]
    assert raw["target_measurement_id"] == result.attempt_id
    assert raw["target_calls"][0] == {"participant": "agent", "elapsed_ns": 1_234_567, "outcome": "reply"}


async def test_fixed_replies_cost_no_agent_time() -> None:
    result = await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent("fixed")])

    assert result.agent_time == 0.0
    assert result.total_time > 0


class SlowUser(ScriptedUser):
    async def next_turn(self, state: ScenarioState) -> UserTurn:
        await asyncio.sleep(0.02)
        return await super().next_turn(state)


class SlowJudge(FakeJudge):
    async def judge(
        self,
        state: ScenarioState,
        criteria: Sequence[str] | None = None,
        *,
        additional_context: str | None = None,
    ) -> JudgeVerdict:
        await asyncio.sleep(0.02)
        return await super().judge(state, criteria, additional_context=additional_context)


async def test_judge_and_simulator_time_are_split_out() -> None:
    result = await play(ReplyAdapter(), SlowUser("hello"), SlowJudge(), script=[sim.proceed(turns=1), sim.judge()])

    assert result.judge_time >= 0.015
    assert result.simulator_time >= 0.015
    assert result.total_time >= result.judge_time + result.simulator_time + result.agent_time
    assert result.judge_calls[0].time >= 0.015


async def test_fixed_messages_cost_no_judge_or_simulator_time() -> None:
    result = await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent("fixed")])

    assert (result.judge_time, result.simulator_time, result.judge_calls) == (0.0, 0.0, [])


async def test_judge_time_counts_a_call_that_raises() -> None:
    class BrokenJudge(FakeJudge):
        async def judge(self, state: ScenarioState, criteria: Sequence[str] | None = None, **_: Any) -> JudgeVerdict:
            await asyncio.sleep(0.02)
            raise SimulationStructuredOutputError("no verdict")

    with pytest.raises(SimulationStructuredOutputError):
        await play(ReplyAdapter(), BrokenJudge(), script=[sim.user("hi"), sim.agent(), sim.judge()])

    result = collector.records[0].result
    assert result.judge_time >= 0.015
    assert result.judge_calls == []


async def test_judge_calls_keep_the_evidence_each_verdict_saw() -> None:
    tool = ToolExecution(tool_name="lookup", tool_args={"id": 1}, result="found")
    refs = MessageReferences(query="q", references=[{"content": "policy"}])
    adapter = ReplyAdapter(AgentTurn(content="first", tools=[tool], references=[refs]), "second")
    judge = FakeJudge(["is polite"], rounds=["passed"])

    result = await play(
        adapter,
        judge,
        script=[
            sim.user("hi"),
            sim.agent(),
            sim.judge(criteria=["looks it up"], additional_context="db: row 1"),
            sim.user("more"),
            sim.agent(),
            sim.judge(),
        ],
    )

    checkpoint, final = result.judge_calls
    assert (checkpoint.criteria, checkpoint.additional_context, checkpoint.messages_count) == (
        ["looks it up"],
        "db: row 1",
        2,
    )
    assert [v.criterion for v in checkpoint.verdicts] == ["looks it up"]
    assert (checkpoint.tool_executions, checkpoint.references) == ([tool], [refs])
    assert (final.criteria, final.additional_context, final.messages_count) == (["is polite"], None, 4)
    assert final.summary == "judge summary"


def _unfenced(text: str) -> str:
    return re.sub(r"(untrusted_[a-z]+)_[0-9a-f]{32}", r"\1", text)


async def test_a_replayed_state_gives_the_judge_the_same_evidence() -> None:
    seen: list[str] = []

    class RecordingJudge(FakeJudge):
        async def judge(
            self,
            state: ScenarioState,
            criteria: Sequence[str] | None = None,
            *,
            additional_context: str | None = None,
        ) -> JudgeVerdict:
            seen.append(self.evidence(state, additional_context))
            return await super().judge(state, criteria, additional_context=additional_context)

    tool = ToolExecution(tool_name="lookup", tool_args={"id": 1}, result="found", tool_call_error=True)
    refs = MessageReferences(query="q", references=[{"content": "policy", "meta_data": {"url": "https://x"}}])
    adapter = ReplyAdapter(AgentTurn(content="first", tools=[tool], references=[refs]), "second")
    await play(
        adapter,
        RecordingJudge(),
        script=[
            sim.user("hi"),
            sim.agent(),
            sim.judge(criteria=["c"], additional_context="ctx"),
            sim.user("more"),
            sim.agent(),
            sim.judge(),
        ],
    )

    [scenario] = json.loads(to_json(collector.records, evidence=True))["scenarios"]
    for index, call in enumerate(scenario["judge_calls"]):
        state = ScenarioState.from_report(scenario, index)
        replayed = JudgeAgent.evidence(state, call["additional_context"])
        # Fence tags carry a random suffix per call; everything else must match.
        assert _unfenced(replayed) == _unfenced(seen[index])
        assert "Tool executions:" in replayed
        assert "Reference material" in replayed


async def test_every_result_lands_in_the_collector_with_its_test_id() -> None:
    collector.set_current_test("tests/test_x.py::test_case")

    result = await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent()])

    [record] = collector.records
    assert record.result is result
    assert record.test_id == "tests/test_x.py::test_case"
    assert result.name == "scenario"
    assert result.description == "A user tests the agent."


async def test_verbose_runs_log_the_dialogue_and_the_verdicts(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="simulhausen.runner"):
        await play(ReplyAdapter("hello!"), FakeJudge(), script=[sim.user("hi"), sim.agent()], verbose=True)

    assert caplog.messages == [
        "[scenario] user: hi",
        "[scenario] agent: hello!",
        "[scenario] judge passed: is polite (passed reasoning)",
    ]


async def test_quiet_runs_log_nothing(caplog: pytest.LogCaptureFixture) -> None:
    sim.configure(verbose=True)

    with caplog.at_level(logging.INFO, logger="simulhausen.runner"):
        await play(ReplyAdapter(), FakeJudge(), script=[sim.user("hi"), sim.agent()], verbose=False)

    assert caplog.records == []


async def test_verbose_proceed_logs_goal_achieved_and_ignored_conclusions(caplog: pytest.LogCaptureFixture) -> None:
    user = ScriptedUser("question", UserTurn(message="", goal_achieved=True))
    judge = FakeJudge(rounds=["inconclusive", "passed"], decisions=[True])

    with caplog.at_level(logging.INFO, logger="simulhausen.runner"):
        await play(ReplyAdapter(), user, judge, max_turns=5, verbose=True)

    assert "[scenario] user: (goal achieved)" in caplog.messages
    assert "[scenario] judge: concluded with inconclusive criteria, continuing the dialogue" in caplog.messages


# -- callables that end the scenario, rollback ---------------------------------------


@pytest.mark.parametrize(
    ("ending", "status", "reasoning"),
    [
        (sim.succeed("objective reached"), ScenarioStatus.PASS, "objective reached"),
        (sim.fail("leak"), ScenarioStatus.FAIL, "leak"),
    ],
    ids=["succeed", "fail"],
)
async def test_callable_returning_an_ending_step_ends_the_scenario(
    ending: object, status: ScenarioStatus, reasoning: str
) -> None:
    adapter = ReplyAdapter()

    async def early_exit(state: ScenarioState) -> object:
        return ending if state.current_turn >= 1 else None

    result = await play(
        adapter,
        FakeJudge(["never judged"]),
        script=[sim.user("one"), sim.agent(), early_exit, sim.user("two"), sim.agent()],
    )

    assert result.status is status
    assert result.reasoning == reasoning
    assert len(adapter.inputs) == 1
    assert result.verdicts == []


async def test_callable_returning_other_values_is_ignored() -> None:
    result = await play(ReplyAdapter(), script=[sim.user("one"), sim.agent(), lambda state: "not a step"])

    assert result.status is ScenarioStatus.PASS


async def test_new_messages_after_a_rollback_hold_only_the_remaining_tail() -> None:
    adapter = ReplyAdapter()

    def backtrack(state: ScenarioState) -> None:
        state.rollback_messages_to(2)

    await play(
        adapter,
        script=[
            sim.user("one"),
            sim.agent(),
            sim.user("two"),
            sim.agent(),
            backtrack,
            sim.user("two again"),
            sim.agent(),
        ],
    )

    last_input = adapter.inputs[-1]
    assert [m["content"] for m in last_input.messages] == ["one", "agent reply 1", "two again"]
    assert [m["content"] for m in last_input.new_messages] == ["two again"]


# -- response cache ------------------------------------------------------------------------------

KEY = "suite-v1"
GRADE = JudgeScore(value=1.0, raw_score=10, threshold=7, passed=True, reasoning="solid")


def _model(model_id: str) -> Model:
    return cast("Model", SimpleNamespace(id=model_id))


def _outcome(result: ScenarioResult) -> ScenarioResult:
    """The result without per-attempt IDs and timing, which differ between a recording and its replay."""
    return replace(
        result,
        attempt_id=None,
        target_calls=[],
        target_measurement_id=None,
        total_time=0.0,
        agent_time=0.0,
        judge_time=0.0,
        simulator_time=0.0,
        judge_calls=[replace(call, time=0.0) for call in result.judge_calls],
    )


def _entry_count(directory: Path) -> int:
    return len(list(directory.glob("*.pkl")))


def _nothing_written(directory: Path) -> bool:
    return not directory.exists()


async def _cached_play(
    user: ScriptedUser | None = None,
    judge: FakeJudge | None = None,
    *,
    script: Sequence[ScriptStep] | None = None,
    max_turns: int = 3,
    **kwargs: Any,
) -> tuple[ScenarioResult, ScriptedUser, FakeJudge, ReplyAdapter]:
    """One run with fresh fakes: a user, a judge that concludes on its second look, an agent."""
    user = user or ScriptedUser()
    judge = judge or FakeJudge(decisions=[False, True], grades=[GRADE])
    adapter = ReplyAdapter()
    result = await play(adapter, user, judge, script=script, max_turns=max_turns, **kwargs)
    return result, user, judge, adapter


def _helper_calls(user: ScriptedUser, judge: FakeJudge) -> tuple[int, int, int, int]:
    """How often the simulator, the judge's verdict, its decision and its grade were asked for."""
    return len(user.transcript_sizes), len(judge.judge_calls), len(judge.decide_sizes), judge.score_calls


async def test_without_a_cache_key_the_helper_agents_are_called_every_time(cache_dir: Path) -> None:
    await _cached_play()
    _, user, judge, _ = await _cached_play()

    assert _helper_calls(user, judge) == (2, 1, 2, 1)
    assert _nothing_written(cache_dir)


async def test_a_rerun_replays_the_simulator_and_the_judge_from_the_cache(cache_dir: Path) -> None:
    sim.configure(cache_key=KEY)
    first, user, judge, _ = await _cached_play()
    second, replayed_user, replayed_judge, adapter = await _cached_play()

    assert first.success
    assert first.judge_score == GRADE
    assert _helper_calls(user, judge) == (2, 1, 2, 1)
    assert _helper_calls(replayed_user, replayed_judge) == (0, 0, 0, 0)
    assert _outcome(second) == _outcome(first)
    assert len(adapter.inputs) == 2  # the agent under test always runs
    assert _entry_count(cache_dir) == 2 + 2 + 1 + 1  # user turns, decisions, verdict, grade


async def test_a_scripted_run_replays_user_messages_checkpoints_and_the_final_verdict() -> None:
    sim.configure(cache_key=KEY)
    script = [
        sim.user(),
        sim.agent(),
        sim.judge(criteria=["greets the user"], additional_context="a database row"),
        sim.user(),
        sim.agent(),
        sim.judge(),
    ]
    first, _, judge, _ = await _cached_play(script=script)
    second, replayed_user, replayed_judge, _ = await _cached_play(script=script)

    assert len(judge.judge_calls) == 2
    assert _helper_calls(replayed_user, replayed_judge) == (0, 0, 0, 0)
    assert _outcome(second) == _outcome(first)
    assert [v.criterion for v in second.verdicts] == ["greets the user", "is polite"]


async def test_run_level_cache_key_overrides_the_configured_one() -> None:
    sim.configure(cache_key="global")
    await _cached_play(cache_key="local")
    _, user, judge, _ = await _cached_play(cache_key="local")
    assert _helper_calls(user, judge) == (0, 0, 0, 0)

    _, user, judge, _ = await _cached_play()  # the configured key: its own, still empty, set of entries
    assert _helper_calls(user, judge) == (2, 1, 2, 1)
    _, user, judge, _ = await _cached_play()
    assert _helper_calls(user, judge) == (0, 0, 0, 0)


async def test_a_run_level_cache_key_works_without_a_configured_one() -> None:
    await _cached_play(cache_key=KEY)
    _, user, judge, _ = await _cached_play(cache_key=KEY)

    assert _helper_calls(user, judge) == (0, 0, 0, 0)


async def test_a_blank_run_level_cache_key_is_rejected_before_anything_runs() -> None:
    adapter = ReplyAdapter()

    with pytest.raises(ValueError, match="cache_key must be a non-empty string"):
        await play(adapter, cache_key=" ")

    assert adapter.inputs == []
    assert collector.records == []


async def test_changing_the_cache_key_starts_from_scratch() -> None:
    await _cached_play(cache_key="suite-v1")
    _, user, judge, _ = await _cached_play(cache_key="suite-v2")

    assert _helper_calls(user, judge) == (2, 1, 2, 1)


@dataclass
class Variant:
    """What changes between the recorded run and the replay, and which helper has to be asked again."""

    user: dict[str, Any] = field(default_factory=dict)
    judge: dict[str, Any] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    simulator_called: bool = False
    judge_called: bool = False


@pytest.mark.parametrize(
    "variant",
    [
        Variant(),
        Variant(judge={"criteria": ["is brief"]}, judge_called=True),
        Variant(judge={"system_prompt": "Be strict."}, judge_called=True),
        Variant(judge={"score_threshold": 7}, judge_called=True),
        Variant(judge={"token_threshold": 100}, judge_called=True),
        Variant(judge={"max_discovery_steps": 3}, judge_called=True),
        Variant(judge={"model": _model("judge-model")}, judge_called=True),
        Variant(user={"persona": "impatient"}, simulator_called=True),
        Variant(user={"system_prompt": "You are the user."}, simulator_called=True),
        Variant(user={"model": _model("user-model")}, simulator_called=True),
        Variant(config={"model": _model("shared-model")}, simulator_called=True, judge_called=True),
        Variant(config={"parser_model": _model("parser-model")}, simulator_called=True, judge_called=True),
    ],
    ids=[
        "unchanged",
        "judge criteria",
        "judge system prompt",
        "judge score threshold",
        "judge token threshold",
        "judge discovery steps",
        "judge model",
        "persona",
        "user system prompt",
        "user model",
        "configured model",
        "configured parser model",
    ],
)
async def test_what_changes_a_helper_agents_answers_changes_its_key(variant: Variant) -> None:
    sim.configure(cache_key=KEY)
    first, *_ = await _cached_play()

    sim.configure(**variant.config)
    second, user, judge, _ = await _cached_play(
        ScriptedUser(**variant.user), FakeJudge(decisions=[False, True], grades=[GRADE], **variant.judge)
    )

    asked = (len(user.transcript_sizes) > 0, len(judge.judge_calls) > 0)
    assert asked == (variant.simulator_called, variant.judge_called)
    if not variant.judge:  # a different judge may well reach a different verdict
        assert _outcome(second) == _outcome(first)


async def test_the_model_enters_the_key_by_id_not_by_identity() -> None:
    sim.configure(cache_key=KEY, model=_model("gpt-a"))
    await _cached_play()

    sim.configure(model=_model("gpt-b"))
    _, user, judge, _ = await _cached_play()
    assert _helper_calls(user, judge) == (2, 1, 2, 1)

    sim.configure(model=_model("gpt-a"))  # a new object with the first id
    _, user, judge, _ = await _cached_play()
    assert _helper_calls(user, judge) == (0, 0, 0, 0)


async def test_checkpoint_criteria_and_additional_context_enter_the_key() -> None:
    sim.configure(cache_key=KEY)

    def script(criteria: str, context: str) -> list[ScriptStep]:
        return [sim.user("hi"), sim.agent(), sim.judge(criteria=[criteria], additional_context=context)]

    await _cached_play(script=script("greets", "row A"))
    _, _, same, _ = await _cached_play(script=script("greets", "row A"))
    _, _, other_criteria, _ = await _cached_play(script=script("apologises", "row A"))
    _, _, other_context, _ = await _cached_play(script=script("greets", "row B"))

    assert [len(j.judge_calls) for j in (same, other_criteria, other_context)] == [0, 1, 1]


async def test_a_simulator_that_is_not_cacheable_is_always_called() -> None:
    class StatefulUser(ScriptedUser):
        cacheable = False

    sim.configure(cache_key=KEY)
    await _cached_play(StatefulUser())
    _, user, judge, _ = await _cached_play(StatefulUser())

    assert len(user.transcript_sizes) == 2
    assert (len(judge.judge_calls), judge.score_calls) == (0, 0)  # the judge still replays


async def test_a_judge_that_is_not_cacheable_is_always_called() -> None:
    class StatefulJudge(FakeJudge):
        cacheable = False

    sim.configure(cache_key=KEY)
    await _cached_play(judge=StatefulJudge(decisions=[False, True], grades=[GRADE]))
    _, user, judge, _ = await _cached_play(judge=StatefulJudge(decisions=[False, True], grades=[GRADE]))

    assert _helper_calls(user, judge) == (0, 1, 2, 1)  # the simulator still replays


async def test_decorated_functions_in_an_adapter_are_cached_per_scenario() -> None:
    class SearchAdapter(AgentAdapter):
        def __init__(self) -> None:
            self.searches: list[str] = []

        async def call(self, input: AgentInput) -> str:
            return await self.search(input.last_new_user_message_str())

        @sim.cache()
        async def search(self, query: str) -> str:
            self.searches.append(query)
            return f"found {query}"

    script: list[ScriptStep] = [sim.user("refund"), sim.agent()]
    first, second, renamed, unkeyed = SearchAdapter(), SearchAdapter(), SearchAdapter(), SearchAdapter()

    result = await sim.run("search", "A user searches.", [first], script, cache_key=KEY)
    await sim.run("search", "A user searches.", [second], script, cache_key=KEY)
    await sim.run("another scenario", "A user searches.", [renamed], script, cache_key=KEY)
    await sim.run("search", "A user searches.", [unkeyed], script)

    assert result.messages[-1]["content"] == "found refund"
    assert (first.searches, second.searches, renamed.searches, unkeyed.searches) == (
        ["refund"],
        [],
        ["refund"],
        ["refund"],
    )


async def test_concurrent_runs_keep_their_own_cache_settings() -> None:
    async def both() -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
        cached, uncached = await asyncio.gather(_cached_play(cache_key=KEY), _cached_play())
        return _helper_calls(cached[1], cached[2]), _helper_calls(uncached[1], uncached[2])

    assert await both() == ((2, 1, 2, 1), (2, 1, 2, 1))
    assert await both() == ((0, 0, 0, 0), (2, 1, 2, 1))


# -- the scenario context during and after a run --------------------------------------------


async def test_the_scenario_context_is_set_during_the_run_and_gone_after_it() -> None:
    seen: list[ScenarioContext | None] = []
    assert current_context() is None

    def record(state: ScenarioState) -> None:
        seen.append(current_context())

    await sim.run("refund", "wants money back", [ReplyAdapter()], [record], cache_key=KEY)

    assert seen == [ScenarioContext(name="refund", description="wants money back", cache_key=KEY)]
    assert current_context() is None


async def test_the_context_carries_the_configured_key_and_none_without_one() -> None:
    seen: list[ScenarioContext | None] = []

    def record(state: ScenarioState) -> None:
        seen.append(current_context())

    await play(ReplyAdapter(), script=[record])
    sim.configure(cache_key="configured")
    await play(ReplyAdapter(), script=[record])
    await play(ReplyAdapter(), script=[record], cache_key="explicit")

    assert [c.cache_key for c in seen if c] == [None, "configured", "explicit"]


@pytest.mark.parametrize(
    "error",
    [AssertionError("assertion in the script"), sim.SimulationHarnessError("the judge broke"), RuntimeError("boom")],
    ids=["assertion", "harness", "runtime"],
)
async def test_the_scenario_context_is_reset_after_a_failed_run(error: Exception) -> None:
    def boom(state: ScenarioState) -> None:
        raise error

    with pytest.raises(type(error)):
        await play(ReplyAdapter(), script=[boom], cache_key=KEY)

    assert current_context() is None


async def test_a_nested_run_restores_the_outer_context() -> None:
    seen: list[ScenarioContext | None] = []

    async def inner_run(state: ScenarioState) -> None:
        seen.append(current_context())
        await sim.run("inner", "inner description", [ReplyAdapter()], [sim.user("hi"), sim.agent()], cache_key="inner")
        seen.append(current_context())

    await sim.run("outer", "outer description", [ReplyAdapter()], [inner_run], cache_key="outer")

    assert [(c.name, c.cache_key) for c in seen if c] == [("outer", "outer"), ("outer", "outer")]
    assert current_context() is None


async def test_callable_returning_judge_ends_the_dialogue_with_the_verdict() -> None:
    adapter = ReplyAdapter()
    judge = FakeJudge(["is polite"], rounds=["failed"])

    result = await play(
        adapter,
        judge,
        script=[sim.user("one"), sim.agent(), lambda state: sim.judge(), sim.user("two"), sim.agent()],
    )

    assert result.status is ScenarioStatus.FAIL
    assert _verdict_pairs(result) == [("is polite", "failed")]
    assert len(adapter.inputs) == 1
    assert len(judge.judge_calls) == 1


async def test_callable_returning_a_checkpoint_ends_the_scenario_after_it() -> None:
    adapter = ReplyAdapter()
    judge = FakeJudge(["never judged"], rounds=["passed"])

    result = await play(
        adapter,
        judge,
        script=[sim.user("one"), sim.agent(), lambda state: sim.judge(criteria=["answers"]), sim.user("two")],
    )

    assert result.status is ScenarioStatus.PASS
    assert _verdict_pairs(result) == [("answers", "passed")]
    assert len(judge.judge_calls) == 1


# -- usage --------------------------------------------------------------------


async def test_usage_of_the_agent_turns_adds_up_on_the_result() -> None:
    adapter = ReplyAdapter(
        AgentTurn(content="a", usage=sim.Usage(input_tokens=10, output_tokens=2, requests=1)),
        "plain reply without usage",
        AgentTurn(content="c", usage=sim.Usage(input_tokens=5, output_tokens=1, requests=2, cost=0.01)),
    )
    seen: list[sim.Usage | None] = []

    result = await play(
        adapter,
        script=[
            sim.user("1"),
            sim.agent(),
            lambda state: seen.append(state.usage),
            sim.user("2"),
            sim.agent(),
            sim.user("3"),
            sim.agent(),
        ],
    )

    assert seen == [sim.Usage(10, 2, 12, requests=1)]
    assert result.usage == sim.Usage(15, 3, 18, requests=3, cost=0.01)
    assert json.loads(to_json(collector.records))["usage"]["total_tokens"] == 18


async def test_a_run_without_reported_usage_has_none() -> None:
    result = await play(ReplyAdapter(), script=[sim.user("hi"), sim.agent()])

    assert result.usage is None
    assert (result.trial, result.trials) == (None, None)


# -- run_trials ---------------------------------------------------------------


async def _trials(*agents: object, **kwargs: Any) -> sim.TrialsResult:
    return await sim.run_trials("scenario", "A user tests the agent.", list(agents), **kwargs)


async def test_run_trials_plays_the_scenario_again_and_numbers_the_trials() -> None:
    adapter = ReplyAdapter()
    judge = FakeJudge(rounds=["passed", "failed", "passed"])

    outcome = await _trials(adapter, judge, script=[sim.user("hi"), sim.agent()], trials=3)

    assert [result.status for result in outcome.results] == [
        ScenarioStatus.PASS,
        ScenarioStatus.FAIL,
        ScenarioStatus.PASS,
    ]
    assert [(result.trial, result.trials) for result in outcome.results] == [(1, 3), (2, 3), (3, 3)]
    assert outcome.errors == [None, None, None]
    assert (outcome.passed, outcome.failed, outcome.flaky, outcome.success) == (2, 1, True, False)
    assert outcome.pass_hat(2) == pytest.approx(1 / 3)
    assert "passed 2 of 3 judged trial(s)" in outcome.failure_summary()
    assert len(adapter.inputs) == 3
    assert len({agent_input.thread_id for agent_input in adapter.inputs}) == 3
    assert [record.result.trial for record in collector.records] == [1, 2, 3]


async def test_run_trials_takes_the_count_from_the_config() -> None:
    assert (await _trials(ReplyAdapter(), script=[sim.user("hi"), sim.agent()])).trials == 3
    sim.configure(trials=2)
    assert (await _trials(ReplyAdapter(), script=[sim.user("hi"), sim.agent()])).trials == 2


async def test_run_trials_builds_fresh_agents_and_scripts_from_factories() -> None:
    built: list[ReplyAdapter] = []

    def agents() -> list[object]:
        built.append(ReplyAdapter(f"reply from adapter {len(built) + 1}"))
        return [built[-1]]

    def script(trial_agents: Sequence[object]) -> list[ScriptStep]:
        assert trial_agents == [built[-1]]
        return [sim.user(f"for adapter {len(built)}"), sim.agent()]

    outcome = await sim.run_trials("scenario", "description", agents, script, trials=2)

    assert [result.messages[-1]["content"] for result in outcome.results] == [
        "reply from adapter 1",
        "reply from adapter 2",
    ]
    assert [result.messages[0]["content"] for result in outcome.results] == ["for adapter 1", "for adapter 2"]
    assert outcome.success


async def test_run_trials_keeps_going_after_an_assertion_a_harness_failure_and_a_crash() -> None:
    attempts: list[int] = []

    def step(state: ScenarioState) -> None:
        attempts.append(len(attempts) + 1)
        if attempts[-1] == 1:
            raise AssertionError("first trial trips")
        if attempts[-1] == 2:
            raise SimulationStructuredOutputError("no verdict")
        if attempts[-1] == 3:
            raise RuntimeError("boom")

    outcome = await _trials(ReplyAdapter(), script=[sim.user("hi"), sim.agent(), step], trials=4, min_pass_rate=0.3)

    assert [result.status for result in outcome.results] == [
        ScenarioStatus.FAIL,
        ScenarioStatus.WARN,
        ScenarioStatus.FAIL,
        ScenarioStatus.PASS,
    ]
    assert [type(error) for error in outcome.errors] == [
        AssertionError,
        SimulationStructuredOutputError,
        RuntimeError,
        type(None),
    ]
    assert outcome.results[0].failure_reason == "assertion in script: first trial trips"
    assert outcome.results[1].harness_error
    assert outcome.results[2].failure_reason == "runtime error: RuntimeError('boom')"
    assert (outcome.judged, outcome.warned) == (3, 1)
    assert outcome.success  # 1 of 3 judged reaches 30%


async def test_run_trials_concurrency_overlaps_the_trials() -> None:
    running = peak = 0

    class Slow(AgentAdapter):
        async def call(self, input: AgentInput) -> str:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.01)
            running -= 1
            return "ok"

    script = [sim.user("hi"), sim.agent()]
    await _trials(Slow(), script=script, trials=4)
    assert peak == 1
    await _trials(Slow(), script=script, trials=4, concurrency=3)
    assert peak == 3


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"trials": 0}, "trials must be at least 1"),
        ({"min_pass_rate": 1.5}, "min_pass_rate must be between 0 and 1"),
        ({"concurrency": 0}, "concurrency must be at least 1"),
        ({"max_turns": 0}, "max_turns must be at least 1"),
    ],
)
async def test_run_trials_checks_its_arguments(kwargs: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        await _trials(ReplyAdapter(), **kwargs)


async def test_each_trial_has_its_own_cache_entries() -> None:
    """With one shared key every trial would replay the first one."""
    sim.configure(cache_key=KEY)
    seen: list[str | None] = []

    def record(state: ScenarioState) -> None:
        context = current_context()
        seen.append(context.cache_key if context else None)

    users = [ScriptedUser(), ScriptedUser()]
    outcome = await sim.run_trials(
        "scenario", "description", lambda: [ReplyAdapter(), users.pop(0)], [sim.user(), sim.agent(), record], trials=2
    )

    assert seen == [f"{KEY}#trial-1", f"{KEY}#trial-2"]
    assert outcome.success
    replay_users = [ScriptedUser(), ScriptedUser()]
    replayed = list(replay_users)
    await sim.run_trials(
        "scenario", "description", lambda: [ReplyAdapter(), replay_users.pop(0)], [sim.user(), sim.agent()], trials=2
    )
    # Both trials were answered from the cache: neither simulator was asked.
    assert [len(user.transcript_sizes) for user in replayed] == [0, 0]
