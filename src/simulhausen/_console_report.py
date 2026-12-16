"""Case-oriented terminal output for standalone reports and pytest."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from rich.console import Console

from simulhausen._answer_card import exchange
from simulhausen._report_locale import ReportMessages
from simulhausen._review import ReviewCase, review_cases
from simulhausen._snapshot_report import snapshot_details, snapshot_diagnosis, snapshot_title
from simulhausen.diff import _CASE_REASONS
from simulhausen.reporting import (
    _chat_history,
    _execution_error,
    _label,
    _policy_notes,
    _review_reason,
    _usage_text,
    summarize,
)
from simulhausen.types import ScenarioStatus

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from simulhausen.policy import GateDecision
    from simulhausen.reporting import ScenarioRecord
    from simulhausen.types import ScenarioResult


def _brief(value: str) -> str:
    text = " ".join(value.split())
    return text if len(text) <= 144 else text[:143] + "…"


def _evidence(result: ScenarioResult, msg: ReportMessages, *, verbose: bool) -> Iterator[str]:
    report = result._snapshot_report
    reason = _execution_error(result)
    if result.harness_error:
        yield msg("Error (harness)") + (f": {reason}" if reason else "")
    elif reason:
        yield reason
    if result.harness_error and not verbose:
        return
    snapshots = {c.number + report.criterion_count: c for c in report.checks} if report else {}
    verdicts = list(enumerate(result.verdicts, 1))
    if not verbose:
        verdicts = [(i, v) for i, v in verdicts if v.failed] or [(i, v) for i, v in verdicts if v.inconclusive]
        verdicts = verdicts[:1]
    for index, verdict in verdicts:
        if check := snapshots.get(index):
            diagnosis = snapshot_diagnosis(check, msg) if verdict.failed else None
            if diagnosis:
                yield diagnosis
            if verbose or not diagnosis:
                yield f"{msg.text(verdict.status)}: {snapshot_title(check, msg)}"
            details = snapshot_details(check, verdict.passed, msg)
            if verbose:
                yield from details
            elif (
                isinstance(check.expected, list)
                and isinstance(check.observed, list)
                and len(check.expected) == len(check.observed)
            ):
                yield from details[1:2]
            else:
                yield from details[:1]
        else:
            if verdict.failed:
                yield msg("failed criterion: {criterion}", criterion=verdict.criterion)
            else:
                yield f"{msg.text(verdict.status)}: {verdict.criterion}"
            if verdict.reasoning:
                yield verdict.reasoning
    score = result.judge_score
    if score and (verbose or not score.passed):
        yield msg("judge score {score}/10 (threshold {threshold})", score=score.raw_score, threshold=score.threshold)
        if score.reasoning:
            yield score.reasoning
    if result.reasoning and result.reasoning not in (reason or "") and (verbose or not verdicts or score):
        yield result.reasoning
    if verbose:
        if result.tool_calls:
            yield msg("Tools (in order)") + ": " + " → ".join(result.tool_calls)
        if result.messages:
            yield from _chat_history(result.messages).splitlines()
        if result.status is ScenarioStatus.FAIL and not report and result.answer_reference and exchange(result):
            yield f"{msg('Reference answer')}: {result.answer_reference.answer}"
            if result.answer_reference.source:
                yield f"{msg('Source')}: {result.answer_reference.source}"


def _case_lines(case: ReviewCase, msg: ReportMessages, *, verbose: bool) -> Iterator[str]:
    example, decision = case.example, case.decision
    if decision:
        status = msg.text(decision.status.upper())
        if decision.critical and decision.status != "fail":
            status += " · " + msg("critical")
    elif example:
        status = example.status.upper()
    else:
        return
    yield f"{status}  {case.test_id or case.name or msg('(no scenario recorded)')}"
    if case.test_id and case.name:
        yield "  " + case.name
    if decision:
        if decision.reason in {"Below trial pass threshold", "Trial pass threshold met"}:
            if case.failed:
                yield "  " + msg(
                    "Passed {passed}/{judged} (minimum {minimum:g}%)",
                    passed=case.passed,
                    judged=case.passed + case.failed,
                    minimum=100 * decision.trial_pass_rate,
                )
        else:
            yield "  " + (msg.text(decision.reason) if decision.reason in _CASE_REASONS else decision.reason)
        if decision.missing:
            yield "  " + msg("Missing attempts: {count}", count=decision.missing)
    if example is None:
        return
    for result in case.attempts if verbose else [example]:
        if verbose:
            yield f"  {result.status.upper()}  {_label(result, msg)} · " + msg(
                "Time: {total:.1f}s ({agent:.1f}s in the agent)", total=result.total_time, agent=result.agent_time
            )
        elif result.trial and result.trials:
            yield "  " + msg(
                "Trial {trial}/{total}: {status}", trial=result.trial, total=result.trials, status=result.status.upper()
            )
        elif decision and decision.status != result.status:
            yield "  " + msg("Attempt: {status}", status=result.status.upper())
        if not verbose and result.status is ScenarioStatus.PASS:
            continue
        for line in _evidence(result, msg, verbose=verbose):
            yield "  " + (line if verbose else _brief(line))


def print_console(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None,
    locale: str,
    verbose: bool = False,
    anonymous: bool = False,
    benchmark: bool = False,
    exit_code: int | None = None,
    rerun: Callable[[str], str] | None = None,
    report_path: str | None = None,
) -> None:
    msg = ReportMessages(locale)
    console = Console(markup=False, highlight=False, emoji=False)
    stats = summarize(records)

    def write(line: str, *, style: str | None = None) -> None:
        # Keep terminal control sequences in model output inert.
        safe = re.sub(r"[\x00-\x1f\x7f-\x9f]", lambda match: repr(match[0])[1:-1], line)
        console.print(safe, style=style)

    if not records and gate is None:
        return
    cases = review_cases(records, gate)
    if anonymous:
        for index, case in enumerate(cases, 1):
            if case.needs_review:
                write(msg("Case {index}", index=index) + " · " + _review_reason(case, msg, anonymous=True))
    else:
        for case in cases:
            affected = case.needs_review
            if not affected and not verbose:
                continue
            for index, line in enumerate(_case_lines(case, msg, verbose=verbose)):
                write(line, style="bold" if index == 0 else None)
            if len(cases) > 1 and len(case.attempts) > 1:
                write(
                    "  "
                    + msg(
                        "Attempts: {passed} PASS, {failed} FAIL, {warned} WARN.",
                        passed=case.passed,
                        failed=case.failed,
                        warned=case.warned,
                    )
                )
            if affected and rerun and case.test_id and case.attempts:
                write("  " + msg("Rerun: {command}", command=rerun(case.test_id)), style="cyan")
            if affected and not report_path and case.example and case.example.artifact_dir:
                write("  " + msg("Artifacts: {path}", path=case.example.artifact_dir))
            if affected:
                write("")
        if verbose and stats.usage:
            write(msg("agent usage {usage}", usage=_usage_text(stats.usage, msg)))
        if verbose and stats.reliability:
            write(msg("Reliability over trials ({flaky} flaky)", flaky=stats.flaky))
            for group in stats.reliability:
                value = msg.number(group.pass_hat(), ".2f") if group.judged else "-"
                marker = f" ({msg('flaky')})" if group.flaky else ""
                rate = f"{group.passed}/{group.judged} PASS" if group.judged else msg("not verified")
                write(f"  {group.name}{marker} · {rate} · pass^k={value}")

    if report_path:
        write(msg("Report: {path}", path=report_path))
    if gate:
        for note in _policy_notes(gate, msg, anonymous=True):
            write(note)
        verdict = msg("Suite gate: {status}", status=gate.status.upper())
    elif benchmark:
        verdict = msg("Benchmark (non-blocking)")
    else:
        status = "FAIL" if stats.failed else "WARN" if stats.warned else "PASS"
        verdict = msg("Simulations: {status}", status=status)
    if exit_code and (
        benchmark or (gate.pytest_exit_code_before_gate if gate else not stats.failed and not stats.warned)
    ):
        verdict = msg("pytest failed") + " · " + verdict
    if exit_code is not None:
        verdict += " · " + msg("exit {code}", code=exit_code)
    counts = msg(
        "Attempts: {passed} PASS, {failed} FAIL, {warned} WARN.",
        passed=stats.passed,
        failed=stats.failed,
        warned=stats.warned,
    )
    if not exit_code and not stats.failed and not stats.warned and stats.total and (not gate or gate.status == "pass"):
        verdict += " · " + msg("Attempts passed: {count}", count=stats.passed)
    else:
        write(counts)
    if exit_code or (gate and gate.status == "fail") or (not gate and not benchmark and stats.failed):
        style = "bold red"
    elif stats.failed or stats.warned or (gate and gate.status == "warn"):
        style = "bold yellow"
    else:
        style = "bold green"
    write(verdict, style=style)
