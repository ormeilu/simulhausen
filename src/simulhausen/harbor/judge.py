"""Verifier: grade a recorded dialogue and turn the outcome into Harbor's ``reward.json``.

The judge phase rebuilds the :class:`~simulhausen.ScenarioState` from ``transcript.json``,
with the scenario's name and description from the verifier's own scenario file, and
grades it with the same pieces a live :func:`simulhausen.run` uses:
:meth:`JudgeAgent.judge` for the scenario's criteria on the whole dialogue and for every
checkpoint's criteria on the dialogue up to that checkpoint, :meth:`JudgeAgent.score` when
``score_threshold`` is set, and the declarative checks. The outcome is an ordinary
:class:`~simulhausen.ScenarioResult`, so PASS, FAIL and WARN follow the usual rules.

Harbor knows only numbers, and only a reward file counts: the script's exit code is
ignored, and a missing ``reward.json`` is recorded as a verifier error. That is how WARN
stays out of the mean by default (``--warn-reward skip``), the way it stays out of
simulhausen's pass rate. Everything else, from the verdicts and their reasoning to the
times, goes to ``simulhausen-result.json`` next to it.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING, Any, Final, Literal

from simulhausen import __version__
from simulhausen._report_locale import ReportMessages
from simulhausen._snapshot_report import (
    failure_summary,
    snapshot_details,
    snapshot_stage,
    snapshot_timeline,
    snapshot_title,
)
from simulhausen.agents import JudgeAgent
from simulhausen.events import _attempt, _set_verdict, _span
from simulhausen.exceptions import SimulationHarnessError
from simulhausen.harbor.models import resolve_model
from simulhausen.harbor.paths import RESULT_FILE, REWARD_FILE, TRANSCRIPT_MARKDOWN_FILE
from simulhausen.harbor.registered_checks import evaluate_registered
from simulhausen.harbor.spec import JudgeCheckpointSpec, RegisteredCheck, SnapshotEqualsCheck
from simulhausen.harbor.transcript import FILTERED_TRANSCRIPT_FORMAT, _transcript_markdown, write_json, write_text
from simulhausen.reporting import ScenarioRecord, collector, serialize_records
from simulhausen.types import CriterionVerdict, ScenarioResult, ScenarioStatus, _SnapshotCheck, _SnapshotReport

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from simulhausen.evidence_export import _Redactor
    from simulhausen.harbor.registered_checks import RegisteredCheckProvider
    from simulhausen.harbor.spec import CheckSpec, ScenarioSpec
    from simulhausen.harbor.transcript import Transcript
    from simulhausen.types import CriterionStatus, JudgeScore, ScenarioState

__all__ = [
    "RESULT_FORMAT",
    "REWARD_MODES",
    "WARN_REWARDS",
    "CheckOutcome",
    "GradedCriterion",
    "Judgement",
    "RewardMode",
    "WarnReward",
    "build_judge",
    "judge_transcript",
    "needs_judge",
    "prepare_judge",
    "remove_stale_results",
    "unreadable_transcript",
    "write_judge_outputs",
]

logger = logging.getLogger(__name__)

RESULT_FORMAT: Final = "simulhausen-result/1"

# binary: {"reward": 1 | 0}, which keeps Harbor's mean and pass@k working.
# detailed: also the judge score, the criteria pass rate and one key per criterion and check.
type RewardMode = Literal["binary", "detailed"]
# What a WARN writes: skip = no reward.json (a verifier error in Harbor), zero = {"reward": 0}.
type WarnReward = Literal["skip", "zero"]
REWARD_MODES: Final[tuple[RewardMode, ...]] = ("binary", "detailed")
WARN_REWARDS: Final[tuple[WarnReward, ...]] = ("skip", "zero")

_MARK: Final = {"passed": "✅", "failed": "❌", "inconclusive": "❔"}


@dataclass(frozen=True)
class GradedCriterion:
    """A verdict with its place in the scenario file.

    ``number`` is 1-based in file order: the scenario's ``criteria`` first, then each
    checkpoint's criteria in script order. ``step`` is the checkpoint's script index,
    ``None`` for the scenario's own criteria.
    """

    number: int
    verdict: CriterionVerdict
    step: int | None = None


@dataclass(frozen=True)
class CheckOutcome:
    """A declarative check and whether it held; numbered like :class:`GradedCriterion`."""

    number: int
    type: str
    label: str
    passed: bool | None
    step: int | None = None
    name: str | None = None
    snapshot: str | None = None
    provider: RegisteredCheckProvider | None = None
    reasoning: str | None = None

    @property
    def status(self) -> CriterionStatus:
        if self.passed is None:
            return "inconclusive"
        return "passed" if self.passed else "failed"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for key in ("name", "snapshot", "provider", "reasoning"):
            if data[key] is None:
                del data[key]
        return data


@dataclass
class Judgement:
    """Everything the judge phase found, and what it writes for Harbor."""

    spec: ScenarioSpec
    result: ScenarioResult
    criteria: list[GradedCriterion] = field(default_factory=list)
    checks: list[CheckOutcome] = field(default_factory=list)
    transcript: Transcript | None = None
    judge_time: float = 0.0

    @property
    def status(self) -> ScenarioStatus:
        return self.result.status

    def reward(self, mode: RewardMode = "binary", warn: WarnReward = "skip") -> dict[str, int | float] | None:
        """The ``reward.json`` payload; ``None`` for a WARN with ``warn="skip"``.

        ``reward`` is 1 for PASS and 0 otherwise. ``detailed`` adds ``judge_score`` (0-1,
        when scored), ``criteria_pass_rate`` (passed among the criteria that got a passed
        or failed verdict) and ``criterion_<n>`` / ``check_<n>`` (1 or 0). Inconclusive
        criteria get no key: Harbor takes only numbers, and 0 would call them failed.
        """
        status = self.status
        if status is ScenarioStatus.WARN and warn == "skip":
            return None
        payload: dict[str, int | float] = {"reward": 1 if status is ScenarioStatus.PASS else 0}
        if mode == "detailed":
            if self.result.judge_score is not None:
                payload["judge_score"] = round(self.result.judge_score.value, 4)
            judged = [graded for graded in self.criteria if not graded.verdict.inconclusive]
            if judged:
                payload["criteria_pass_rate"] = round(sum(g.verdict.passed for g in judged) / len(judged), 4)
            for graded in judged:
                payload[f"criterion_{graded.number}"] = int(graded.verdict.passed)
            for check in self.checks:
                if check.passed is not None:
                    payload[f"check_{check.number}"] = int(check.passed)
        return payload

    def to_json_dict(self, reward: dict[str, int | float] | None) -> dict[str, Any]:
        """``simulhausen-result.json``: the outcome with its reasons, and the reward written."""
        result = self.result
        return {
            "format": RESULT_FORMAT,
            "simulhausen_version": __version__,
            "scenario": {"id": self.spec.id, "name": self.spec.name, "description": self.spec.description},
            "status": result.status.value,
            "reason": (result.reasoning or "") if result.success else result.failure_summary(),
            "reward": reward,
            "verdicts": [
                {"number": graded.number, "step": graded.step, **graded.verdict.model_dump(mode="json")}
                for graded in self.criteria
            ],
            "score": result.judge_score.model_dump(mode="json") if result.judge_score else None,
            "checks": [check.to_dict() for check in self.checks],
            "turns": result.turns,
            "stop_reason": self.transcript.stop_reason if self.transcript else None,
            "attempt_id": self.transcript.thread_id if self.transcript else None,
            "snapshots": [s.model_dump(mode="json") for s in self.transcript.snapshots] if self.transcript else [],
            "world_seed": self.transcript.world_seed if self.transcript else None,
            "generated_inputs": self.transcript.generated_inputs if self.transcript else {},
            "job_starts": [start.model_dump(mode="json") for start in self.transcript.job_starts]
            if self.transcript
            else [],
            "job_waits": [wait.model_dump(mode="json") for wait in self.transcript.job_waits]
            if self.transcript
            else [],
            "condition_waits": [wait.model_dump(mode="json") for wait in self.transcript.condition_waits]
            if self.transcript
            else [],
            "total_time": result.total_time,
            "agent_time": result.agent_time,
            "judge_time": self.judge_time,
            "record": serialize_records([ScenarioRecord(result=result)])[0],
        }

    def markdown(self, *, locale: str = "en") -> str:
        """The outcome as markdown, for the top of the verifier's `transcript.md`."""
        return _judgement_markdown(self.result, self.criteria, self.checks, ReportMessages(locale))


def _judgement_markdown(
    result: ScenarioResult,
    criteria: list[GradedCriterion],
    checks: list[CheckOutcome],
    msg: ReportMessages,
    *,
    redact: Callable[[str], str] = str,
    redact_reasoning: Callable[[str], str] = str,
    redactor: _Redactor | None = None,
) -> str:
    lines = ["## " + msg("Outcome: {status}", status=result.status.value.upper()), ""]
    if result.success:
        if result.reasoning:
            lines += [redact_reasoning(result.reasoning), ""]
    elif reason := failure_summary(result):
        lines += [redact(reason), ""]
    if criteria:
        lines.append("### " + msg("Criteria"))
        for graded in criteria:
            where = " " + msg("(checkpoint script[{step}])", step=graded.step) if graded.step is not None else ""
            verdict = graded.verdict
            lines.append(
                f"- {_MARK[verdict.status]} {graded.number}. {redact(verdict.criterion)}{where}: "
                f"{redact_reasoning(verdict.reasoning)}"
            )
        lines.append("")
    if (score := result.judge_score) is not None:
        mark = _MARK["passed" if score.passed else "failed"]
        reason = redact_reasoning(score.reasoning) if score.reasoning else "-"
        summary = msg("{score}/10, threshold {threshold}", score=score.raw_score, threshold=score.threshold)
        lines += ["### " + msg("Judge score"), "", f"{mark} {summary}: {reason}", ""]
    if checks:
        check_lines: list[str] = []
        snapshot_lines: list[str] = []
        stages: list[tuple[int, str]] = []
        snapshots = {check.number: check for check in result._snapshot_report.checks} if result._snapshot_report else {}
        for check in checks:
            where = " " + msg("(script[{step}])", step=check.step) if check.step is not None else ""
            mark = _MARK[check.status]
            if (snapshot := snapshots.get(check.number)) is not None:
                title = snapshot_title(snapshot, msg, markdown=True, redact=redact)
                target = check_lines
                if (
                    redactor is None
                    and snapshot.capture_step is not None
                    and (stage := snapshot_stage(snapshot, check.status, msg))
                ):
                    stages.append((snapshot.capture_step, f"- {mark} {stage}"))
                    target = snapshot_lines
                target.append(f"- {mark} {check.number}. {title}{where}")
                target.extend(snapshot_details(snapshot, check.passed is True, msg, markdown=True, redactor=redactor))
                continue
            reasoning = f": {redact_reasoning(check.reasoning)}" if check.reasoning else ""
            check_lines.append(f"- {mark} {check.number}. {redact(check.label)}{where}{reasoning}")
        if check_lines:
            lines += ["### " + msg("Checks"), *check_lines]
        lines += snapshot_timeline(stages, snapshot_lines, msg, heading="### " + msg("What happened"))
    if result.target_calls_replayed:
        lines += [msg("Response times come from the original recording."), ""]
    return "\n".join(lines).rstrip() + "\n"


def build_judge(spec: ScenarioSpec, model: str | None) -> JudgeAgent:
    """The judge for ``spec``, on the model ``--model`` or the environment names.

    Module-level so tests (and embedders) can swap in a judge that needs no model.
    """
    return JudgeAgent(
        spec.criteria,
        resolve_model("judge", model, spec.judge_model),
        score_threshold=spec.score_threshold,
    )


def _mismatch(spec: ScenarioSpec, transcript: Transcript) -> str | None:
    """Why ``transcript`` cannot be graded against ``spec``; ``None`` when it can."""
    if transcript.scenario.id != spec.id:
        return f"the transcript is of scenario {transcript.scenario.id!r}, not {spec.id!r}"
    if not _condition_evidence_matches(spec, transcript):
        return "recorded condition waits do not match the scenario's wait_condition steps"
    if not transcript.finished:
        # An interrupted dialogue never reached its later checkpoints; it is not graded anyway.
        return None
    expected_captures = [
        (index, *source) for index, step in enumerate(spec.steps) if (source := step.snapshot_source())
    ]
    if expected_captures != [(snap.step, snap.name, snap.reader) for snap in transcript.snapshots]:
        return "recorded world snapshots do not match the scenario's capture steps"
    expected_starts = [
        (index, step.start_job.name, step.start_job.job) for index, step in enumerate(spec.steps) if step.start_job
    ]
    if expected_starts != [(start.step, start.name, start.registration) for start in transcript.job_starts]:
        return "recorded job starts do not match the scenario's start_job steps"
    expected_waits = [(index, step.wait_job.name) for index, step in enumerate(spec.steps) if step.wait_job]
    if expected_waits != [(wait.step, wait.name) for wait in transcript.job_waits]:
        return "recorded job waits do not match the scenario's wait_job steps"
    expected = [(index, spec.steps[index].kind) for index in spec.checkpoint_steps()]
    recorded = [(checkpoint.step, checkpoint.kind) for checkpoint in transcript.checkpoints]
    if recorded != expected:
        return (
            f"the transcript has checkpoints at {recorded}, the scenario file at {expected} "
            "(script index, kind): it was played from another version of the scenario"
        )
    return None


def _condition_evidence_matches(spec: ScenarioSpec, transcript: Transcript) -> bool:
    expected = [(index, condition) for index, step in enumerate(spec.steps) if (condition := step.wait_condition)]
    waits = transcript.condition_waits
    if len(waits) > len(expected) or (transcript.finished and len(waits) != len(expected)):
        return False
    for (index, condition), wait in zip(expected, waits, strict=False):
        if wait.step != index or wait.condition != condition or not wait.condition.matches(condition.expected):
            return False
        if wait.status != "matched" and (transcript.finished or wait is not waits[-1]):
            return False
        if wait.status == "unavailable" and not transcript.harness_error:
            return False
        if wait.status != "unavailable":
            matched = condition.matches(wait.observed)
            if not wait.samples or matched != (wait.status == "matched"):
                return False
    return True


def _judged_state(
    spec: ScenarioSpec, transcript: Transcript, limit: int | None = None, *, before_step: int | None = None
) -> ScenarioState:
    """The first ``limit`` messages (all by default) as the judge grades them.

    The scenario's name and description come from the verifier's scenario file, not from
    the transcript: nothing the agent phase wrote may shape the judge's instructions.
    """
    return transcript.to_state(limit, name=spec.name, description=spec.description, before_step=before_step)


def _checks(
    spec: ScenarioSpec, transcript: Transcript, state: ScenarioState, prefixes: dict[int, ScenarioState]
) -> tuple[list[CheckOutcome], list[_SnapshotCheck]]:
    injected = frozenset(transcript.injected)
    snapshots = {snapshot.name: snapshot for snapshot in transcript.snapshots}
    message_counts = {checkpoint.step: checkpoint.message_count for checkpoint in transcript.checkpoints}
    snapshot_checks: list[_SnapshotCheck] = []

    def evaluate(number: int, check: CheckSpec, observed: ScenarioState, step: int | None = None) -> CheckOutcome:
        with _span("check", check.type, check=number, **({"step": step} if step is not None else {})):
            label = check.describe()
            snapshot = None
            provider = None
            reasoning = None
            if isinstance(check, RegisteredCheck):
                label = check.name or label
                snapshot = check.snapshot
                captured = snapshots.get(snapshot) if snapshot is not None else None
                if captured is not None and step is not None and captured.step >= step:
                    captured = None
                limit = message_counts[step] if step is not None else None
                result = evaluate_registered(
                    check,
                    lambda: _judged_state(spec, transcript.model_copy(deep=True), limit, before_step=step),
                    captured,
                )
                passed, provider, reasoning = result.passed, result.provider, result.reasoning
            elif isinstance(check, SnapshotEqualsCheck):
                snapshot = check.snapshot
                captured = snapshots[snapshot]
                value = captured.value
                actual = json.dumps(value, sort_keys=True)
                passed = actual == json.dumps(check.expected, sort_keys=True)
                label += f" (observed {actual})"
                snapshot_checks.append(
                    _SnapshotCheck(
                        number=number,
                        name=check.name,
                        snapshot=snapshot,
                        step=step,
                        expected=check.expected,
                        observed=value,
                        report=check.report,
                        capture_step=captured.step,
                    )
                )
            else:
                passed = check.evaluate(observed, injected)
                if passed is None:
                    scope = "requests" if check.type == "tool_not_called" else "completed executions"
                    label += f" (the adapter did not provide complete evidence of tool {scope})"
            status = ScenarioStatus.WARN if passed is None else ScenarioStatus.PASS if passed else ScenarioStatus.FAIL
            _set_verdict(status)
            return CheckOutcome(number, check.type, label, passed, step, check.name, snapshot, provider, reasoning)

    outcomes = [evaluate(number, check, state) for number, check in enumerate(spec.checks, 1)]
    for index, step in enumerate(spec.steps):
        if (check := step.check) is not None:
            outcomes.append(evaluate(len(outcomes) + 1, check, prefixes[index], index))
    return outcomes, snapshot_checks


class _Grading:
    """The judge's verdicts and score, collected in file order until the harness breaks."""

    def __init__(self) -> None:
        self.criteria: list[GradedCriterion] = []
        self.score: JudgeScore | None = None
        self.summaries: list[str] = []

    def add(self, verdicts: list[CriterionVerdict], summary: str, step: int | None = None) -> None:
        start = len(self.criteria) + 1
        self.criteria += [GradedCriterion(start + offset, verdict, step) for offset, verdict in enumerate(verdicts)]
        self.summaries.append(summary)

    async def run(
        self, judge: JudgeAgent, spec: ScenarioSpec, state: ScenarioState, prefixes: dict[int, ScenarioState]
    ) -> None:
        if spec.criteria:
            with _span("judge", "judge"):
                final = await judge.judge(state, None, additional_context=spec.additional_context)
            self.add(final.verdicts, final.summary)
        for index, step in enumerate(spec.steps):
            if isinstance(checkpoint := step.judge, JudgeCheckpointSpec):
                with _span("judge", "judge", step=index):
                    verdict = await judge.judge(
                        prefixes[index], checkpoint.criteria, additional_context=checkpoint.additional_context
                    )
                self.add(verdict.verdicts, verdict.summary, index)
        if spec.score_threshold is not None:
            with _span("judge", "score"):
                self.score = await judge.score(state)


def needs_judge(spec: ScenarioSpec) -> bool:
    """Whether grading ``spec`` asks the judge anything (criteria or judge checkpoints)."""
    return bool(spec.criteria) or any(isinstance(step.judge, JudgeCheckpointSpec) for step in spec.steps)


def prepare_judge(spec: ScenarioSpec, model: str | None) -> JudgeAgent | None:
    """The judge grading ``spec`` will need, built now; ``None`` when only checks are graded.

    ``run`` calls it before the dialogue, so a missing model or SDK fails before anything
    is spent on playing.
    """
    return build_judge(spec, model) if needs_judge(spec) else None


def _conclude(
    spec: ScenarioSpec,
    transcript: Transcript | None,
    state: ScenarioState | None,
    started: float,
    *,
    grading: _Grading | None = None,
    checks: list[CheckOutcome] | None = None,
    snapshot_checks: list[_SnapshotCheck] | None = None,
    failure: str | None = None,
    harness: str | None = None,
) -> Judgement:
    """Build the :class:`ScenarioResult` from what was found and report it to the collector."""
    grading = grading or _Grading()
    checks = checks or []
    verdicts = [graded.verdict for graded in grading.criteria]
    verdicts.extend(
        CriterionVerdict(
            criterion=check.label,
            status=check.status,
            reasoning=check.reasoning
            or (f"Deterministic {check.type} check" + (f" at script[{check.step}]" if check.step is not None else "")),
        )
        for check in checks
    )
    reasons = [failure] if failure else []
    reasons += [f"check failed: {check.label}" for check in checks if check.passed is False]
    score_ok = grading.score is None or grading.score.passed
    # A failure found before the harness broke is certain, so it stays a FAIL; without one
    # the scenario could not be verified (WARN). A live run behaves alike: a failed
    # checkpoint ends it before a later judge call can break.
    certain_failure = bool(reasons) or any(v.failed for v in verdicts) or not score_ok
    if harness:
        reasons.append(harness)
    failure_reason = "; ".join(reasons) or None
    snapshot_report = None
    if snapshot_checks:
        numbers = {check.number for check in snapshot_checks}
        other_failures = [failure] if failure else []
        other_failures += [
            f"check failed: {check.label}" for check in checks if check.passed is False and check.number not in numbers
        ]
        if harness:
            other_failures.append(harness)
        snapshot_report = _SnapshotReport(
            checks=snapshot_checks,
            criterion_count=len(grading.criteria),
            failure_reason="; ".join(other_failures) or None,
        )
    judge_time = time.perf_counter() - started
    played = transcript.total_time if transcript else 0.0
    result = ScenarioResult(
        name=spec.name,
        attempt_id=transcript.thread_id if transcript else None,
        description=spec.description,
        success=failure_reason is None and all(v.passed for v in verdicts) and score_ok,
        verdicts=verdicts,
        judge_score=grading.score,
        messages=[m.to_message() for m in transcript.messages] if transcript else [],
        tool_calls=state.tool_call_names() if state else [],
        turns=transcript.turns if transcript else 0,
        reasoning=grading.summaries[0] if grading.summaries else None,
        failure_reason=failure_reason,
        harness_error=harness is not None and not certain_failure,
        total_time=played + judge_time,
        agent_time=transcript.agent_time if transcript else 0.0,
        target_calls=list(transcript.target_calls) if transcript else [],
        target_measurement_id=transcript.thread_id if transcript and transcript.target_calls else None,
        _snapshot_report=snapshot_report,
        answer_reference=spec.answer_reference,
    )
    _set_verdict(result.status)
    collector.add(result)
    return Judgement(spec, result, grading.criteria, checks, transcript, judge_time)


async def judge_transcript(
    spec: ScenarioSpec,
    transcript: Transcript,
    *,
    model: str | None = None,
    judge: JudgeAgent | None = None,
    events_dir: str | Path | None = None,
) -> Judgement:
    """Grade ``transcript`` against ``spec``'s criteria, checkpoints, score and checks.

    The judge is built (on ``model`` or the model the environment or the scenario names)
    only when there are criteria to grade; pass ``judge`` to supply your own. A dialogue
    the harness broke is WARN without asking the judge, one the agent under test broke
    (a runtime error) is FAIL, and a judge that fails to answer (a
    :class:`~simulhausen.SimulationHarnessError` or any other exception) makes the
    scenario WARN unless a failure was already certain. The result is also added to
    :data:`simulhausen.collector`.
    """
    with _attempt("judge", events_dir, source_id=transcript.thread_id):
        judgement = await _grade_transcript(spec, transcript, model=model, judge=judge)
        judgement.result.target_calls_replayed = bool(transcript.target_calls)
        return judgement


async def _grade_transcript(
    spec: ScenarioSpec,
    transcript: Transcript,
    *,
    model: str | None = None,
    judge: JudgeAgent | None = None,
) -> Judgement:
    spec.require_gradable()
    started = time.perf_counter()
    if transcript.format == FILTERED_TRANSCRIPT_FORMAT:
        return _conclude(
            spec, transcript, None, started, harness="cannot regrade: the evidence export omitted recorded data"
        )
    state = _judged_state(spec, transcript)
    if problem := _mismatch(spec, transcript):
        return _conclude(spec, transcript, state, started, harness=problem)
    waits = [
        CheckOutcome(
            number,
            "job_wait",
            wait.error or f"job {wait.name!r} completed",
            None if wait.status == "unavailable" else wait.status == "completed",
            wait.step,
        )
        for number, wait in enumerate(transcript.job_waits, 1)
    ]
    waits.extend(
        CheckOutcome(
            number,
            "wait_condition",
            wait.error or f"condition reader {wait.condition.reader!r} matched",
            None if wait.status == "unavailable" else wait.status == "matched",
            wait.step,
        )
        for number, wait in enumerate(transcript.condition_waits, len(waits) + 1)
    )
    waits.sort(key=lambda wait: wait.step if wait.step is not None else -1)
    waits = [replace(wait, number=number) for number, wait in enumerate(waits, 1)]
    if transcript.harness_error:
        return _conclude(
            spec, transcript, state, started, checks=waits, harness=f"the dialogue did not finish: {transcript.error}"
        )
    if transcript.stop_reason == "error":
        failure = None if any(wait.passed is False for wait in waits) else f"runtime error: {transcript.error}"
        return _conclude(spec, transcript, state, started, checks=waits, failure=failure)
    # The dialogue as it stood at each checkpoint, by script index.
    prefixes = {
        c.step: _judged_state(spec, transcript, c.message_count, before_step=c.step) for c in transcript.checkpoints
    }
    checks, snapshot_checks = _checks(spec, transcript, state, prefixes)
    checks.extend(replace(wait, number=number) for number, wait in enumerate(waits, len(checks) + 1))
    grading = _Grading()
    harness: str | None = None
    judge = judge or prepare_judge(spec, model)
    if judge is not None:
        try:
            await grading.run(judge, spec, state, prefixes)
        except SimulationHarnessError as exc:
            harness = f"harness failure: {exc!r}"
        except Exception as exc:
            # Whatever breaks the judge leaves the scenario unverified: still a result, never a crash.
            logger.exception("[%s] the judge failed", spec.id)
            harness = f"harness failure: {exc!r}"
    return _conclude(
        spec,
        transcript,
        state,
        started,
        grading=grading,
        checks=checks,
        snapshot_checks=snapshot_checks,
        harness=harness,
    )


def unreadable_transcript(spec: ScenarioSpec, reason: str) -> Judgement:
    """The WARN judgement for a transcript that is missing or cannot be read."""
    with _attempt("judge"):
        return _conclude(spec, None, None, time.perf_counter(), harness=reason)


def remove_stale_results(out_dir: Path) -> None:
    """Delete the ``reward.json`` and ``simulhausen-result.json`` of an earlier run.

    The CLI calls it before anything else, so neither a WARN nor a configuration error
    leaves an old reward behind.
    """
    for name in (REWARD_FILE, RESULT_FILE):
        (out_dir / name).unlink(missing_ok=True)


def write_judge_outputs(
    out_dir: Path, judgement: Judgement, mode: RewardMode = "binary", warn: WarnReward = "skip", *, locale: str = "en"
) -> dict[str, int | float] | None:
    """Write ``simulhausen-result.json``, ``transcript.md`` and, last, ``reward.json``.

    Returns the reward written, ``None`` when a WARN wrote none.
    """
    msg = ReportMessages(locale)
    remove_stale_results(out_dir)
    reward = judgement.reward(mode, warn)
    write_json(out_dir / RESULT_FILE, judgement.to_json_dict(reward))
    if judgement.transcript is not None:
        outcome = judgement.markdown(locale=locale)
        write_text(out_dir / TRANSCRIPT_MARKDOWN_FILE, _transcript_markdown(judgement.transcript, outcome, msg))
    if reward is not None:
        # Last: Harbor reads this file as the verdict.
        write_json(out_dir / REWARD_FILE, reward)
    return reward
