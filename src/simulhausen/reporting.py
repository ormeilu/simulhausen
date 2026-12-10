"""Result collection and reports: rich console table, markdown (PR/MR comment), JSON."""

from __future__ import annotations

import json
import os
import re
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit
from uuid import UUID

from simulhausen._comment_budget import MAX_COMMENT_CASES, CommentBudget
from simulhausen._report_locale import ReportMessages
from simulhausen._snapshot_report import (
    snapshot_details,
    snapshot_diagnosis,
    snapshot_stage,
    snapshot_timeline,
    snapshot_title,
)
from simulhausen._timing_report import target_timing_lines
from simulhausen.config import get_config
from simulhausen.types import (
    CriterionVerdict,
    JudgeCall,
    JudgeScore,
    ScenarioResult,
    ScenarioStatus,
    TargetCallTiming,
    TrialsResult,
    Usage,
    _SnapshotReport,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from simulhausen.diff import ReportDiff
    from simulhausen.evidence_export import EvidenceExportPolicy, _Redactor
    from simulhausen.policy import GateDecision
    from simulhausen.types import Message

__all__ = [
    "REPORT_MARKER",
    "Collector",
    "ScenarioRecord",
    "SummaryStats",
    "collector",
    "deserialize_records",
    "group_trials",
    "render_console",
    "serialize_records",
    "summarize",
    "to_comment",
    "to_json",
    "to_markdown",
]

# Hidden marker at the top of the markdown report, so bots and scripts can find
# (or filter) simulation comments on a pull/merge request.
REPORT_MARKER = "<!-- simulhausen-report -->"

_current_test: ContextVar[str | None] = ContextVar("simulhausen_current_test", default=None)


@dataclass
class ScenarioRecord:
    """One scenario result, tied to the pytest test that produced it."""

    result: ScenarioResult
    test_id: str | None = None
    provenance: dict[str, str] = field(default_factory=dict)


@dataclass
class Collector:
    """Accumulates results over a session; ``run()`` feeds it."""

    records: list[ScenarioRecord] = field(default_factory=list)

    def set_current_test(self, nodeid: str | None) -> None:
        _current_test.set(nodeid)

    def drop_test_records(self, nodeid: str) -> None:
        """Forget a test's records before it reruns (pytest-rerunfailures):
        the report keeps only the last attempt, without duplicates."""
        self.records = [r for r in self.records if r.test_id != nodeid]

    def add(self, result: ScenarioResult) -> None:
        self.records.append(ScenarioRecord(result=result, test_id=_current_test.get()))

    def _record_provenance(self, result: ScenarioResult, provenance: dict[str, str]) -> None:
        for record in reversed(self.records):
            if record.result is result:
                record.provenance = provenance
                return

    def clear(self) -> None:
        self.records = []

    @property
    def passed(self) -> list[ScenarioRecord]:
        return [r for r in self.records if r.result.status is ScenarioStatus.PASS]

    @property
    def failed(self) -> list[ScenarioRecord]:
        """Real failures; WARN (not verified) is not among them."""
        return [r for r in self.records if r.result.status is ScenarioStatus.FAIL]

    @property
    def warned(self) -> list[ScenarioRecord]:
        return [r for r in self.records if r.result.status is ScenarioStatus.WARN]


collector = Collector()

_CONSOLE_STATUS = {
    ScenarioStatus.PASS: "[green]PASS[/green]",
    ScenarioStatus.FAIL: "[red]FAIL[/red]",
    ScenarioStatus.WARN: "[yellow]WARN[/yellow]",
}

_MD_STATUS = {
    ScenarioStatus.PASS: "✅ PASS",
    ScenarioStatus.FAIL: "❌ FAIL",
    ScenarioStatus.WARN: "⚠️ WARN",
}

_CONSOLE_MARK = {"passed": "[green]✓[/green]", "failed": "[red]✗[/red]", "inconclusive": "[yellow]?[/yellow]"}
_MD_MARK = {"passed": "✅", "failed": "❌", "inconclusive": "❔"}

# Pass-rate bands for the headline emoji. A boolean headline (any failure is
# red) cannot tell a regression from noise once a suite has dozens of
# LLM-judged scenarios, so the colour follows the pass rate instead.
PASS_RATE_GREEN = 90.0
PASS_RATE_YELLOW = 75.0

# Progress bar cells: ▓ passed, ▒ not verified (WARN), ░ failed.
_BAR_WIDTH = 10
_BAR_PASS = "▓"  # nosec B105 - a bar cell, not a password
_BAR_WARN = "▒"
_BAR_FAIL = "░"


@dataclass
class SummaryStats:
    """Run totals shared by the console and markdown reports."""

    total: int
    passed: int
    warned: int
    turns_total: int
    tool_calls_total: int
    unique_tools: list[str]
    criteria_total: int
    criteria_passed: int
    criteria_inconclusive: int
    script_errors: int
    total_time: float
    agent_time: float
    judge_time: float = 0.0
    simulator_time: float = 0.0
    # Tokens, model requests and cost of the agent under test; None when no scenario reported any.
    usage: Usage | None = None
    # Scenarios played several times (run_trials), one entry per scenario.
    reliability: list[TrialsResult] = field(default_factory=list)

    @property
    def flaky(self) -> int:
        """Scenarios whose trials both passed and failed."""
        return sum(1 for trials in self.reliability if trials.flaky)

    @property
    def failed(self) -> int:
        return self.total - self.passed - self.warned

    @property
    def judged(self) -> int:
        """Scenarios that got a verdict at all (PASS + FAIL)."""
        return self.passed + self.failed

    @property
    def pass_rate(self) -> float:
        """Share of passed among judged scenarios. WARN is neither numerator nor
        denominator: a scenario that could not be verified says nothing about the agent."""
        return self.passed / self.judged * 100 if self.judged else 0.0


def group_trials(records: list[ScenarioRecord]) -> list[TrialsResult]:
    """The records that came from ``run_trials``, grouped back into one entry per scenario (per test)."""
    groups: dict[tuple[str | None, str], TrialsResult] = {}
    for record in records:
        if record.result.trials is None:
            continue
        group = groups.setdefault((record.test_id, record.result.name), TrialsResult(name=record.result.name))
        group.results.append(record.result)
    for group in groups.values():
        group.results.sort(key=lambda result: result.trial or 0)
    return list(groups.values())


def _total_usage(results: list[ScenarioResult]) -> Usage | None:
    total: Usage | None = None
    for result in results:
        if result.usage is not None:
            total = result.usage if total is None else total + result.usage
    return total


def _usage_text(usage: Usage, msg: ReportMessages) -> str:
    """``12,345 tokens (10,000 in / 2,345 out), 7 model requests, $0.0123``; the parts the source reported."""
    text = msg(
        "{total:,} tokens ({input:,} in / {output:,} out)",
        total=usage.total_tokens,
        input=usage.input_tokens,
        output=usage.output_tokens,
    )
    if usage.requests:
        text += ", " + msg("{count} model request(s)", count=usage.requests)
    if usage.cost is not None:
        text += f", ${msg.number(usage.cost, '.4f')}"
    return text


def _label(result: ScenarioResult, msg: ReportMessages) -> str:
    """The scenario name, with ``(trial 2/5)`` for a run_trials() trial."""
    if result.trial is None or result.trials is None:
        return result.name
    return msg("{name} (trial {trial}/{total})", name=result.name, trial=result.trial, total=result.trials)


def summarize(records: list[ScenarioRecord]) -> SummaryStats:
    results = [r.result for r in records]
    seen: dict[str, None] = {}
    for result in results:
        for tool in result.tool_calls:
            seen.setdefault(tool)
    return SummaryStats(
        total=len(results),
        passed=sum(r.status is ScenarioStatus.PASS for r in results),
        warned=sum(r.status is ScenarioStatus.WARN for r in results),
        turns_total=sum(r.turns for r in results),
        tool_calls_total=sum(len(r.tool_calls) for r in results),
        unique_tools=list(seen),
        criteria_total=sum(len(r.verdicts) for r in results),
        criteria_passed=sum(1 for r in results for v in r.verdicts if v.passed),
        criteria_inconclusive=sum(1 for r in results for v in r.verdicts if v.inconclusive),
        script_errors=sum(1 for r in results if r.failure_reason and not r.harness_error),
        total_time=sum(r.total_time for r in results),
        agent_time=sum(r.agent_time for r in results),
        judge_time=sum(r.judge_time for r in results),
        simulator_time=sum(r.simulator_time for r in results),
        usage=_total_usage(results),
        reliability=group_trials(records),
    )


def progress_bar(stats: SummaryStats) -> str:
    """PASS/WARN/FAIL shares as exactly ``_BAR_WIDTH`` cells of ▓▒░.

    The bar counts ALL scenarios while the pass rate next to it counts only
    judged ones (WARN excluded). The mismatch is deliberate: the rate answers
    "how well does the agent do", the bar "how much of the suite did we check".
    """
    parts = [(_BAR_PASS, stats.passed), (_BAR_WARN, stats.warned), (_BAR_FAIL, stats.failed)]
    if stats.total <= 0:
        return _BAR_FAIL * _BAR_WIDTH
    exact = {char: count / stats.total * _BAR_WIDTH for char, count in parts if count}
    # Every non-empty category gets at least one cell: otherwise a single
    # failure rounds down to zero and the bar shows a spotless run.
    cells = {char: max(1, int(share)) for char, share in exact.items()}
    # Largest remainder: hand out the cells lost to rounding down, or take back
    # the ones the one-cell minimum overspent, by distance from the exact share.
    while sum(cells.values()) < _BAR_WIDTH:
        cells[max(cells, key=lambda char: exact[char] - cells[char])] += 1
    while sum(cells.values()) > _BAR_WIDTH:
        cells[min((c for c in cells if cells[c] > 1), key=lambda char: exact[char] - cells[char])] -= 1
    return "".join(char * cells[char] for char, _ in parts if char in cells)


def status_emoji(stats: SummaryStats) -> str:
    """Headline colour from the pass rate; 🟢 also needs full coverage.

    Green with WARNs present would lie: a run where part of the suite was not
    verified and the rest passed would show 🟢 100%.
    """
    if stats.pass_rate >= PASS_RATE_GREEN and not stats.warned:
        return "🟢"
    return "🟡" if stats.pass_rate >= PASS_RATE_YELLOW else "🔴"


def _chat_history(
    messages: list[Message], *, redact: Callable[[str], str] = str, dialogue: Callable[[str], str] = str
) -> str:
    """The dialogue as ``User: ...`` / ``Agent: ...`` lines (names from configure())."""
    config = get_config()
    names = {"user": config.user_name, "assistant": config.agent_name}
    return "\n".join(f"{redact(names.get(m['role'], m['role']))}: {dialogue(m['content'])}" for m in messages)


def _criteria_count(result: ScenarioResult) -> str:
    return f"{len(result.passed_criteria)}/{len(result.verdicts)}"


def _gate_reasons(gate: GateDecision, msg: ReportMessages, redact: Callable[[str], str] = str) -> list[str]:
    from simulhausen.diff import _POLICY_REASONS

    critical = {}
    for case in gate.cases:
        if case.critical and case.status != "pass":
            reason = "product failure" if case.status == "fail" else "unverified"
            source = f"Critical scenario {case.test_id} / {case.name}: {reason}"
            critical[source] = msg(
                "Critical scenario {test} / {name}: {reason}",
                test=case.test_id,
                name=case.name,
                reason=msg.text(reason),
            )
    lines = []
    for reason in gate.reasons:
        filtered = redact(reason)
        # Match sensitive literals against the original text before translating it.
        if filtered == reason:
            if reason in critical:
                filtered = redact(critical[reason])
            elif reason in _POLICY_REASONS or reason == "All gate thresholds met":
                filtered = redact(msg.text(reason))
        lines.append(filtered)
    return lines


def _gate_summary(gate: GateDecision, msg: ReportMessages) -> list[str]:
    lines = []
    if gate.pytest_exit_code_before_gate:
        lines.append(msg("Pytest exit code before gate: {code}", code=gate.pytest_exit_code_before_gate))
    return [
        *lines,
        msg(
            "Verification: {verified}/{total} cases (min_verification={minimum:g})",
            verified=gate.verified,
            total=gate.total,
            minimum=gate.min_verification,
        ),
        msg(
            "Ordinary scenarios: {passed}/{verified} verified cases passed (fail_below={fail:g}, warn_below={warn:g})",
            passed=gate.ordinary_passed,
            verified=gate.ordinary_verified,
            fail=gate.fail_below,
            warn=gate.warn_below,
        ),
    ]


def _case_lines(gate: GateDecision, msg: ReportMessages, redact: Callable[[str], str] = str) -> list[str]:
    from simulhausen.diff import _CASE_REASONS

    lines = []
    for case in gate.cases:
        name = (
            f"{redact(case.test_id or msg('(outside pytest)'))} / {redact(case.name or msg('(no scenario recorded)'))}"
        )
        priority = msg("critical") if case.critical else msg("ordinary")
        status = msg.text(case.status.upper())
        reason = redact(case.reason)
        if reason == case.reason and reason in _CASE_REASONS:
            reason = redact(msg.text(reason))
        attempts = msg(
            "[attempts: {passed} PASS, {failed} FAIL, {warned} WARN, {missing} missing; "
            "trial_pass_rate={rate:g}, min_judged_fraction={minimum:g}]",
            passed=case.passed,
            failed=case.failed,
            warned=case.warned,
            missing=case.missing,
            rate=case.trial_pass_rate,
            minimum=case.min_judged_fraction,
        )
        lines.append(f"{name} ({priority}): {status} ({reason}) {attempts}")
    return lines


def render_console(records: list[ScenarioRecord], *, gate: GateDecision | None = None, locale: str = "en") -> None:
    """Final rich table plus a summary line (called from pytest_terminal_summary)."""
    from rich.console import Console
    from rich.markup import escape
    from rich.table import Table

    msg = ReportMessages(locale)
    console = Console()
    if gate is not None:
        console.print(msg("Suite gate: {status}", status=gate.status.upper()), style="bold")
        for line in [*_gate_reasons(gate, msg), *_gate_summary(gate, msg), *_case_lines(gate, msg)]:
            console.print(line, markup=False, highlight=False)
        if not records:
            return
    stats = summarize(records)
    warn_title = f", WARN {stats.warned}" if stats.warned else ""
    table = Table(
        title=msg(
            "Simulations: {passed}/{judged} passed ({rate:.0f}%)",
            passed=stats.passed,
            judged=stats.judged,
            rate=stats.pass_rate,
        )
        + warn_title,
        show_lines=True,
        title_style="bold",
    )
    table.add_column(msg("Scenario"), overflow="fold")
    table.add_column(msg("Status"), justify="center")
    table.add_column(msg("Turns"), justify="right")
    table.add_column(msg("Time"), justify="right")
    table.add_column(msg("Tools (in order)"), overflow="fold")
    table.add_column(msg("Criteria and judge verdicts"), overflow="fold")
    table.add_column(msg("Dialogue"), overflow="fold", max_width=48)

    for record in records:
        result = record.result
        details: list[str] = []
        report = result._snapshot_report
        failure_reason = report.failure_reason if report is not None else result.failure_reason
        if failure_reason:
            details.append(f"[red]{escape(failure_reason)}[/red]")
        snapshots = {check.number + report.criterion_count: check for check in report.checks} if report else {}
        for index, verdict in enumerate(result.verdicts, 1):
            mark = _CONSOLE_MARK[verdict.status]
            if (snapshot := snapshots.get(index)) is not None:
                details.append(f"{mark} {escape(snapshot_title(snapshot, msg))}")
                details.extend(f"  {escape(line)}" for line in snapshot_details(snapshot, verdict.passed, msg))
            else:
                details.append(f"{mark} {escape(verdict.criterion)} [dim]({escape(verdict.reasoning)})[/dim]")
        if result.judge_score is not None:
            score = result.judge_score
            mark = _CONSOLE_MARK["passed" if score.passed else "failed"]
            label = msg(
                "judge score {score}/10 (threshold {threshold})", score=score.raw_score, threshold=score.threshold
            )
            details.append(f"{mark} {label} [dim]({escape(score.reasoning or '-')})[/dim]")
        if result.reasoning:
            details.append(f"[dim]{escape(result.reasoning)}[/dim]")
        tools = "\n".join(f"{i}. {escape(name)}" for i, name in enumerate(result.tool_calls, 1)) or "-"
        table.add_row(
            escape(_label(result, msg)),
            _CONSOLE_STATUS[result.status],
            str(result.turns),
            msg("{seconds:.1f}s", seconds=result.total_time),
            tools,
            "\n".join(details) or "-",
            escape(_chat_history(result.messages)) or "-",
        )

    console.print()
    console.print(table)
    summary = msg(
        "[bold]Summary:[/bold] pass rate {rate:.0f}% "
        "([green]{passed} passed[/green] / [red]{failed} failed[/red] of {judged} judged); "
        "[yellow]{warned} not verified (WARN)[/yellow] of {total} total; "
        "criteria {criteria_passed}/{criteria_total} passed ({inconclusive} inconclusive); "
        "turns {turns}; tool calls {calls} ({tools} unique); script/runtime errors {errors}; "
        "time {time:.1f}s (agent {agent:.1f}s, judge {judge:.1f}s, simulator {simulator:.1f}s)",
        rate=stats.pass_rate,
        passed=stats.passed,
        failed=stats.failed,
        judged=stats.judged,
        warned=stats.warned,
        total=stats.total,
        criteria_passed=stats.criteria_passed,
        criteria_total=stats.criteria_total,
        inconclusive=stats.criteria_inconclusive,
        turns=stats.turns_total,
        calls=stats.tool_calls_total,
        tools=len(stats.unique_tools),
        errors=stats.script_errors,
        time=stats.total_time,
        agent=stats.agent_time,
        judge=stats.judge_time,
        simulator=stats.simulator_time,
    )
    if stats.usage:
        summary += "; " + msg("agent usage {usage}", usage=_usage_text(stats.usage, msg))
    console.print(summary)
    if stats.reliability:
        reliability = Table(title=msg("Reliability over trials ({flaky} flaky)", flaky=stats.flaky), title_style="bold")
        for column in ("Scenario", "Trials", "PASS", "FAIL", "WARN", "Pass rate", "pass^k"):
            reliability.add_column(
                msg.text(column), justify="left" if column == "Scenario" else "right", overflow="fold"
            )
        for trials in stats.reliability:
            reliability.add_row(
                escape(trials.name) + (f" [yellow]({msg('flaky')})[/yellow]" if trials.flaky else ""),
                str(trials.trials),
                str(trials.passed),
                str(trials.failed),
                str(trials.warned),
                f"{trials.pass_rate:.0%}" if trials.judged else "-",
                msg.number(trials.pass_hat(), ".2f") if trials.judged else "-",
            )
        console.print(reliability)


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _inline_text(text: str) -> str:
    """Keep author- and judge-supplied text inside its Markdown line."""
    return _html_escape(" ".join(text.splitlines()))


def _table_row(*cells: str) -> str:
    return "| " + " | ".join(cells) + " |"


def _html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# Cap on an error's length in the markdown report: the gist of the assertion
# shows, while huge payloads (whole agent replies inside an assert message) do
# not bloat the comment; the full dialogue is in the section below anyway.
FAILURE_REASON_LIMIT = 600


def _failure_block(reason: str, msg: ReportMessages, *, harness_error: bool) -> list[str]:
    """The error as <pre><code>: line breaks survive and the markdown stays intact."""
    text = (
        reason if len(reason) <= FAILURE_REASON_LIMIT else reason[:FAILURE_REASON_LIMIT] + "\n" + msg("… (truncated)")
    )
    label = msg("Harness failure (WARN, not an agent failure)") if harness_error else msg("Script/runtime error")
    return [f"**{label}:**", "", f"<pre><code>{_html_escape(text)}</code></pre>", ""]


def _ci_job_url() -> str:
    """Link to the CI job, from GitLab or GitHub Actions environment variables."""
    if url := os.environ.get("CI_JOB_URL"):
        return url
    server, repo, run_id = (os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    if server and repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return ""


_COMMENT_PUNCTUATION = str.maketrans({char: f"&#{ord(char)};" for char in "\\`*[]!#~@"})


def _comment_text(value: str) -> str:
    text = " ".join(value.split()).encode("utf-8", errors="replace").decode("utf-8")
    return _html_escape(text).translate(_COMMENT_PUNCTUATION)


def _comment_url(value: str) -> str:
    if not value:
        return ""
    try:
        url = urlsplit(value)
    except ValueError:
        return ""
    if url.scheme not in {"http", "https"} or not url.netloc or url.username is not None:
        return ""
    return quote(value, safe=":/?%&=+#;,$!@~'", errors="replace")


def _comment_job(budget: CommentBudget, msg: ReportMessages) -> str:
    url = _comment_url(_ci_job_url())
    return budget.take("\n" + msg("CI job: {url}", url=url) + "\n") if url else ""


def _comment_id(value: str, *, max_chars: int = 80) -> str:
    """Bound each user-controlled identifier, including node IDs with pytest parameter values."""
    text = " ".join(value.split())
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return f"<code>{_comment_text(text)}</code>"


def _comment_attempt(
    attempt_id: str | None, artifact_dir: str | None, msg: ReportMessages, *, opaque_only: bool = False
) -> tuple[str, ...]:
    if not attempt_id:
        return ("",)
    if opaque_only:
        try:
            attempt_id = str(UUID(attempt_id))
        except ValueError:
            return ("",)
    label = msg("attempt {identifier}", identifier=_comment_id(attempt_id))
    identifier = f" ({label})"
    if (
        artifact_dir
        and (job := _comment_url(os.environ.get("CI_JOB_URL", "")))
        and (project := os.environ.get("CI_PROJECT_DIR"))
    ):
        directory = Path(artifact_dir)
        try:
            relative = directory.resolve().relative_to(Path(project).resolve())
        except ValueError:
            pass
        else:
            url = f"{job.rstrip('/')}/artifacts/browse/{quote(relative.as_posix())}/"
            return f" ([{label}](<{url}>))", identifier
    return (identifier,)


def to_comment(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None = None,
    comparison: ReportDiff | None = None,
    export_policy: EvidenceExportPolicy | None = None,
    locale: str = "en",
    max_bytes: int | None = None,
) -> str:
    """UTF-8 bounded CI comment containing counts, identifiers and links to the evidence."""
    return _render_comment(
        records,
        gate=gate,
        comparison=comparison,
        anonymous=export_policy is not None,
        locale=locale,
        max_bytes=max_bytes,
    )


def _render_comment(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None,
    comparison: ReportDiff | None,
    anonymous: bool,
    locale: str,
    artifact_dirs: frozenset[str] = frozenset(),
    max_bytes: int | None = None,
) -> str:
    from simulhausen.diff import _CASE_REASONS, _POLICY_REASONS

    msg = ReportMessages(locale)
    budget = CommentBudget(max_bytes, locale=locale)
    counts = dict.fromkeys(ScenarioStatus, 0)
    # Link a case to one observed nonpassing attempt, even if a later trial passed.
    attempts: dict[tuple[str | None, str | None], ScenarioResult] = {}
    for record in records:
        status = record.result.status
        counts[status] += 1
        key = record.test_id, record.result.name
        previous = attempts.get(key)
        if status is not ScenarioStatus.PASS and (
            previous is None or (status is ScenarioStatus.FAIL and previous.status is ScenarioStatus.WARN)
        ):
            attempts[key] = record.result
    title = msg("Suite gate: {status}", status=gate.status.upper()) if gate else msg("Simulation results")
    heading = budget.take(f"{REPORT_MARKER}\n## {title}\n")
    totals = msg(
        "Attempts: {passed} PASS, {failed} FAIL, {warned} WARN.",
        passed=counts[ScenarioStatus.PASS],
        failed=counts[ScenarioStatus.FAIL],
        warned=counts[ScenarioStatus.WARN],
    )
    totals = budget.take(f"\n{totals}\n")
    comparison_summary = comparison._comment_summary(budget, msg) if comparison is not None else ""
    details: list[str] = []
    if gate is not None:
        details = [
            msg(
                "Verified {verified}/{total} cases (minimum {minimum:g}). "
                "Ordinary scenarios passed {passed}/{ordinary} (FAIL below {fail:g}, WARN below {warn:g}).",
                verified=gate.verified,
                total=gate.total,
                minimum=gate.min_verification,
                passed=gate.ordinary_passed,
                ordinary=gate.ordinary_verified,
                fail=gate.fail_below,
                warn=gate.warn_below,
            ),
        ]
        if gate.pytest_exit_code_before_gate:
            details.append(msg("Pytest exit code before gate: {code}", code=gate.pytest_exit_code_before_gate))
        # Critical rules are represented by their case decisions below. Suite-level reasons are static labels.
        policy_reasons = _POLICY_REASONS | {"All gate thresholds met"}
        details.extend(
            msg.text(reason) if reason in policy_reasons else _comment_text(reason)
            for reason in gate.reasons
            if not reason.startswith("Critical scenario ") and (not anonymous or reason in _POLICY_REASONS)
        )
        affected = {
            (case.test_id, case.name): (
                "Critical case unverified" if case.critical and case.status == "unverified" else case.reason
            )
            for case in sorted(gate.cases, key=lambda case: not case.critical)
            if case.status != "pass"
        }
    else:
        affected = {key: attempt.status.value.upper() for key, attempt in attempts.items()}
    rows = []
    has_diagnosis = False
    for index, ((test_id, name), reason) in enumerate(list(affected.items())[:MAX_COMMENT_CASES], 1):
        # A pytest parameter ID can contain the raw prompt or arguments supplied to the test.
        public_id = test_id.partition("[")[0] if test_id else None
        case_id = " / ".join(_comment_id(value) for value in (public_id, name) if value is not None)
        if anonymous:
            case_id = msg("Case {index}", index=index)
            if gate is not None and reason not in _CASE_REASONS | {"Critical case unverified"}:
                reason = msg("Case requires review")
        if reason in _CASE_REASONS or reason == "Critical case unverified":
            reason = msg.text(reason)
        else:
            reason = _comment_text(reason)
        attempt = attempts.get((test_id, name))
        attempt_ref = (
            _comment_attempt(
                attempt.attempt_id,
                attempt.artifact_dir if not anonymous or attempt.artifact_dir in artifact_dirs else None,
                msg,
                opaque_only=anonymous,
            )
            if attempt
            else ("",)
        )
        variants = tuple(f"- {reason}: {case_id}{reference}" for reference in attempt_ref)
        if not anonymous and attempt and attempt.status is ScenarioStatus.FAIL and (story := attempt._snapshot_report):
            for check in story.checks:
                if diagnosis := snapshot_diagnosis(check, msg):
                    lead = f"- **{_comment_text(diagnosis)}**"
                    variants = (*(f"{lead} · {case_id}{ref}" for ref in attempt_ref), lead, *variants)
                    has_diagnosis = True
                    break
        rows.append(variants)
    job = "" if has_diagnosis else _comment_job(budget, msg)
    case_details = budget.take_cases(
        rows, total=len(affected), omitted=lambda count: msg("{count} additional cases in the full report", count=count)
    )
    if has_diagnosis:
        job = _comment_job(budget, msg)
    comparison_details = (
        comparison._comment_details(budget, msg, anonymous=anonymous, artifact_dirs=artifact_dirs)
        if comparison is not None and comparison_summary
        else ""
    )
    gate_info = ""
    for detail in details:
        gate_info += budget.take(("" if gate_info else "\n") + detail + "\n")
    if has_diagnosis:
        return heading + case_details + totals + gate_info + comparison_summary + comparison_details + job
    return heading + gate_info + totals + case_details + comparison_summary + comparison_details + job


def to_markdown(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None = None,
    export_policy: EvidenceExportPolicy | None = None,
    comparison: ReportDiff | None = None,
    locale: str = "en",
) -> str:
    """Markdown for a pull/merge request comment (GitHub and GitLab flavours).

    An overview table, every scenario's details (criteria, tools, dialogue)
    folded under one <details> block, and a summary table at the end.
    """
    redactor = export_policy._redactor() if export_policy else None
    if redactor is not None:
        redactor.observe(_report_payload(records, evidence=True, gate=gate))
        _observe_snapshot_reports(records, redactor)
    return _render_markdown(records, gate=gate, redactor=redactor, locale=locale, comparison=comparison)


def _render_markdown(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None,
    redactor: _Redactor | None,
    locale: str,
    comparison: ReportDiff | None = None,
) -> str:
    msg = ReportMessages(locale)
    redact = redactor.text if redactor is not None else str
    reasoning = redactor.reasoning if redactor is not None else str
    dialogue = redactor.dialogue if redactor is not None else str
    stats = summarize(records)
    warn_part = f" · ⚠️ WARN {stats.warned}" if stats.warned else ""
    lines = [
        REPORT_MARKER,
        (
            f"## 🤖 {msg('Simulations')}: {status_emoji(stats)} {stats.pass_rate:.0f}% {progress_bar(stats)}"
            f" · PASS {stats.passed} / FAIL {stats.failed}{warn_part}"
        ),
        "",
    ]
    if gate is not None:
        lines[1:1] = [
            "## " + msg("Suite gate: {status}", status=gate.status.upper()),
            "",
            *(f"- {_md_escape(_html_escape(line))}" for line in _gate_reasons(gate, msg, redact)),
            *(f"- {_md_escape(_html_escape(line))}" for line in _gate_summary(gate, msg)),
            "",
            f"<details><summary>{msg('Case decisions')}</summary>",
            "",
            *(f"- {_md_escape(_html_escape(line))}" for line in _case_lines(gate, msg, redact)),
            "",
            "</details>",
            "",
        ]
    if comparison is not None:
        lines.extend(comparison.latency_markdown(msg, anonymous=redactor is not None))
    if job_url := _ci_job_url():
        lines += [msg("CI job: {url}", url=job_url), ""]

    lines += [
        "<details>",
        f"<summary>📋 <b>{msg('Scenario overview')}</b> ({stats.total})</summary>",
        "",
        _table_row(msg("Scenario"), msg("Status"), msg("Criteria"), msg("Turns"), msg("Time"), msg("Tools (in order)")),
        "|---|:-:|:-:|--:|--:|---|",
    ]
    for record in records:
        result = record.result
        tools = " → ".join(f"`{_inline_text(redact(name))}`" for name in result.tool_calls) or "-"
        lines.append(
            f"| {_md_escape(_inline_text(redact(_label(result, msg))))} | {_MD_STATUS[result.status]} "
            f"| {_criteria_count(result)} "
            f"| {result.turns} | {msg('{seconds:.1f}s', seconds=result.total_time)} | {tools} |"
        )
    lines += ["", "</details>", ""]

    # Per-scenario sections go under one more <details>: with 40+ scenarios the
    # comment unfolded into a wall of headings that buried the overview and summary.
    lines += ["<details>", f"<summary>🔍 <b>{msg('Detailed results')}</b> ({stats.total})</summary>", ""]
    for record in records:
        result = record.result
        turns = msg("{count} turn(s)", count=result.turns)
        lines += [
            "<details>",
            (
                f"<summary>{_MD_STATUS[result.status]} ({_criteria_count(result)}) · "
                f"<b>{_inline_text(redact(_label(result, msg)))}</b> · {turns}</summary>"
            ),
            "",
        ]
        report = result._snapshot_report
        failure_reason = report.failure_reason if report is not None else result.failure_reason
        if failure_reason:
            lines += _failure_block(redact(failure_reason), msg, harness_error=result.harness_error)
        if result.reasoning:
            lines += [f"**{msg('Judge summary')}:** _{_inline_text(reasoning(result.reasoning))}_", ""]
        if result.judge_score is not None:
            score = result.judge_score
            score_reason = f" (_{_inline_text(reasoning(score.reasoning))}_)" if score.reasoning else ""
            score_display = msg("{score}/10 (threshold {threshold})", score=score.raw_score, threshold=score.threshold)
            mark = _MD_MARK["passed" if score.passed else "failed"]
            lines += [f"**{msg('Judge score')}:** {mark} {score_display}{score_reason}", ""]
        if result.verdicts:
            criteria_lines: list[str] = []
            snapshot_lines: list[str] = []
            stages: list[tuple[int, str]] = []
            snapshots = {check.number + report.criterion_count: check for check in report.checks} if report else {}
            for index, verdict in enumerate(result.verdicts, 1):
                mark = _MD_MARK[verdict.status]
                if (snapshot := snapshots.get(index)) is not None:
                    title = snapshot_title(snapshot, msg, markdown=True, redact=redact)
                    where = " " + msg("(script[{step}])", step=snapshot.step) if snapshot.step is not None else ""
                    check_lines = criteria_lines
                    if (
                        redactor is None
                        and snapshot.capture_step is not None
                        and (stage := snapshot_stage(snapshot, verdict.status, msg))
                    ):
                        stages.append((snapshot.capture_step, f"- {mark} {stage}"))
                        check_lines = snapshot_lines
                    check_lines.append(f"- {mark} {title}{where}")
                    check_lines.extend(
                        snapshot_details(snapshot, verdict.passed, msg, markdown=True, redactor=redactor)
                    )
                else:
                    criterion = _inline_text(redact(verdict.criterion))
                    explanation = _inline_text(reasoning(verdict.reasoning))
                    criteria_lines.append(f"- {mark} {criterion}: _{explanation}_")
            if criteria_lines:
                lines += [f"**{msg('Criteria')}:**", *criteria_lines]
            lines += snapshot_timeline(stages, snapshot_lines, msg, heading=f"**{msg('What happened')}**")
        if result.tool_calls:
            lines += [
                "",
                f"**{msg('Tools')}:** " + " → ".join(f"`{_inline_text(redact(name))}`" for name in result.tool_calls),
            ]
        if result.usage:
            lines += ["", f"**{msg('Agent usage')}:** {_usage_text(result.usage, msg)}"]
        lines.extend(
            target_timing_lines(result.target_calls, msg, redact=redact, replayed=result.target_calls_replayed)
        )
        if history := _chat_history(result.messages, redact=redact, dialogue=dialogue):
            ticks = max((len(run) for run in re.findall(r"`{3,}", history)), default=2)
            fence = "`" * (ticks + 1)
            lines += ["", f"**{msg('Dialogue')}:**", "", fence + "text", history, fence]
        lines += ["", "</details>", ""]
    lines += ["</details>", ""]

    if stats.reliability:
        counts = msg("{scenarios} scenario(s), {flaky} flaky", scenarios=len(stats.reliability), flaky=stats.flaky)
        lines += [
            "<details>",
            f"<summary>🎲 <b>{msg('Reliability over trials')}</b> ({counts})</summary>",
            "",
            _table_row(msg("Scenario"), msg("Trials"), "PASS", "FAIL", "WARN", msg("Pass rate"), "pass^k"),
            "|---|--:|--:|--:|--:|--:|--:|",
        ]
        for trials in stats.reliability:
            rate = f"{trials.pass_rate:.0%}" if trials.judged else "-"
            pass_hat = msg.number(trials.pass_hat(), ".2f") if trials.judged else "-"
            name = _md_escape(_inline_text(redact(trials.name)))
            lines.append(
                f"| {name}{' 🎲' if trials.flaky else ''} | {trials.trials} | {trials.passed} "
                f"| {trials.failed} | {trials.warned} | {rate} | {pass_hat} |"
            )
        lines += [
            "",
            msg("pass^k is the chance that k trials in a row all pass (k = judged trials); 🎲 marks a flaky scenario."),
            "",
            "</details>",
            "",
        ]

    unique_tools = ", ".join(f"`{_inline_text(redact(t))}`" for t in stats.unique_tools) or "-"
    lines += [
        "### 📊 " + msg("Summary"),
        "",
        _table_row(msg("Metric"), msg("Value")),
        "|---|---|",
        _table_row(
            msg("Pass rate"),
            msg(
                "**{rate:.0f}%** (PASS {passed} / FAIL {failed} of {judged} judged)",
                rate=stats.pass_rate,
                passed=stats.passed,
                failed=stats.failed,
                judged=stats.judged,
            ),
        ),
        _table_row(
            msg("⚠️ WARN (not verified)"),
            msg(
                "{warned} of {total}: harness failure or inconclusive criteria; not counted in the pass rate",
                warned=stats.warned,
                total=stats.total,
            ),
        ),
        _table_row(
            msg("Judge criteria"),
            msg(
                "{passed}/{total} passed, {inconclusive} inconclusive",
                passed=stats.criteria_passed,
                total=stats.criteria_total,
                inconclusive=stats.criteria_inconclusive,
            ),
        ),
        _table_row(msg("Dialogue turns"), str(stats.turns_total)),
        _table_row(
            msg("Tool calls"),
            f"{stats.tool_calls_total} ({unique_tools})",
        ),
        _table_row(msg("Script/runtime errors"), str(stats.script_errors)),
        _table_row(
            msg("Time"),
            msg(
                "{total:.1f}s total: {agent:.1f}s in the agent, {judge:.1f}s in the judge, "
                "{simulator:.1f}s in the user simulator",
                total=stats.total_time,
                agent=stats.agent_time,
                judge=stats.judge_time,
                simulator=stats.simulator_time,
            ),
        ),
    ]
    if stats.usage:
        lines.append(_table_row(msg("Agent usage"), _usage_text(stats.usage, msg)))
    if stats.reliability:
        lines.append(
            _table_row(
                msg("Reliability"),
                msg(
                    "{scenarios} scenario(s) played in trials, {flaky} flaky",
                    scenarios=len(stats.reliability),
                    flaky=stats.flaky,
                ),
            )
        )
    lines.append("")
    return "\n".join(lines)


def to_json(
    records: list[ScenarioRecord],
    *,
    evidence: bool = False,
    gate: GateDecision | None = None,
    suite: dict[str, Any] | None = None,
    export_policy: EvidenceExportPolicy | None = None,
) -> str:
    """JSON report (a CI artifact): full results, transcripts included.

    ``evidence=True`` (``--sim-report-evidence``) adds every judge call with what
    the judge ruled on: criteria, additional context, references, tool
    executions with arguments and results. It is off by default, since
    references make the file much bigger and may hold data that should not
    end up in CI artifacts.
    """
    payload = _report_payload(records, evidence=evidence, gate=gate, suite=suite)
    if export_policy is not None:
        redactor = export_policy._redactor()
        redactor.observe(payload if evidence else _report_payload(records, evidence=True, gate=gate, suite=suite))
        _observe_snapshot_reports(records, redactor)
        payload = redactor.project(payload)
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _report_payload(
    records: list[ScenarioRecord],
    *,
    evidence: bool = False,
    gate: GateDecision | None = None,
    suite: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stats = summarize(records)
    payload = {
        "total": stats.total,
        "passed": stats.passed,
        "failed": stats.failed,
        "warned": stats.warned,
        "pass_rate": round(stats.pass_rate, 2),
        "usage": stats.usage.to_dict() if stats.usage else None,
        "reliability": [
            {
                "name": trials.name,
                "trials": trials.trials,
                "passed": trials.passed,
                "failed": trials.failed,
                "warned": trials.warned,
                "pass_rate": round(trials.pass_rate, 4) if trials.judged else None,
                "pass_hat": round(trials.pass_hat(), 4) if trials.judged else None,
                "flaky": trials.flaky,
            }
            for trials in stats.reliability
        ],
        "scenarios": serialize_records(records, evidence=evidence),
    }
    if suite is not None:
        payload["published_suite"] = suite
    if gate is not None:
        payload["gate"] = asdict(gate)
    return payload


def _observe_snapshot_reports(records: list[ScenarioRecord], redactor: _Redactor) -> None:
    for record in records:
        if (report := record.result._snapshot_report) is not None:
            redactor.observe(report.model_dump(mode="json"))


def serialize_records(
    records: list[ScenarioRecord], *, evidence: bool = False, _snapshot_details: bool = False
) -> list[dict[str, Any]]:
    """Plain, execnet-safe payload (the pytest-xdist worker -> controller hop); see :func:`to_json`."""
    return [
        {
            "test_id": record.test_id,
            "name": record.result.name,
            "description": record.result.description,
            "success": record.result.success,
            "status": record.result.status.value,
            "harness_error": record.result.harness_error,
            "turns": record.result.turns,
            "reasoning": record.result.reasoning,
            "failure_reason": record.result.failure_reason,
            "tool_calls": record.result.tool_calls,
            "total_time": record.result.total_time,
            "agent_time": record.result.agent_time,
            "judge_time": record.result.judge_time,
            "simulator_time": record.result.simulator_time,
            "usage": record.result.usage.to_dict() if record.result.usage else None,
            "trial": record.result.trial,
            "trials": record.result.trials,
            "judge_score": record.result.judge_score.model_dump(mode="json") if record.result.judge_score else None,
            "verdicts": [verdict.model_dump(mode="json") for verdict in record.result.verdicts],
            "messages": [dict(message) for message in record.result.messages],
        }
        | (
            {
                "target_calls": [call.model_dump(mode="json") for call in record.result.target_calls],
                "target_measurement_id": record.result.target_measurement_id,
            }
            if record.result.target_calls
            else {}
        )
        | ({"target_calls_replayed": True} if record.result.target_calls_replayed else {})
        | ({"attempt_id": record.result.attempt_id} if record.result.attempt_id is not None else {})
        | ({"artifact_dir": record.result.artifact_dir} if record.result.artifact_dir is not None else {})
        | ({"provenance": record.provenance} if record.provenance else {})
        | ({"judge_calls": [call.to_dict() for call in record.result.judge_calls]} if evidence else {})
        | (
            {"_snapshot_report": record.result._snapshot_report.model_dump(mode="json")}
            if _snapshot_details and record.result._snapshot_report is not None
            else {}
        )
        for record in records
    ]


def _optional_str(value: object) -> str | None:
    return str(value) if value is not None else None


def deserialize_records(payload: list[dict[str, Any]]) -> list[ScenarioRecord]:
    """Rebuild records received from a pytest-xdist worker."""
    records: list[ScenarioRecord] = []
    for item in payload:
        judge_score = item.get("judge_score")
        snapshot_report = item.get("_snapshot_report")
        usage, trial, trials = item.get("usage"), item.get("trial"), item.get("trials")
        messages: list[Message] = [
            {"role": "assistant" if message["role"] == "assistant" else "user", "content": str(message["content"])}
            for message in item.get("messages") or []
        ]
        records.append(
            ScenarioRecord(
                test_id=_optional_str(item.get("test_id")),
                provenance=item.get("provenance") or {},
                result=ScenarioResult(
                    name=str(item["name"]),
                    attempt_id=_optional_str(item.get("attempt_id")),
                    artifact_dir=_optional_str(item.get("artifact_dir")),
                    description=str(item.get("description") or ""),
                    success=bool(item["success"]),
                    turns=int(item.get("turns") or 0),
                    reasoning=_optional_str(item.get("reasoning")),
                    failure_reason=_optional_str(item.get("failure_reason")),
                    harness_error=bool(item.get("harness_error")),
                    tool_calls=[str(name) for name in item.get("tool_calls") or []],
                    total_time=float(item.get("total_time") or 0.0),
                    agent_time=float(item.get("agent_time") or 0.0),
                    target_calls=[TargetCallTiming.model_validate(call) for call in item.get("target_calls", [])],
                    target_measurement_id=_optional_str(item.get("target_measurement_id")),
                    target_calls_replayed=item.get("target_calls_replayed") is True,
                    judge_time=float(item.get("judge_time") or 0.0),
                    simulator_time=float(item.get("simulator_time") or 0.0),
                    judge_calls=[JudgeCall.from_dict(call) for call in item.get("judge_calls") or []],
                    judge_score=JudgeScore.model_validate(judge_score) if judge_score is not None else None,
                    verdicts=[CriterionVerdict.model_validate(verdict) for verdict in item.get("verdicts") or []],
                    messages=messages,
                    usage=Usage.from_dict(usage) if usage else None,
                    trial=int(trial) if trial is not None else None,
                    trials=int(trials) if trials is not None else None,
                    _snapshot_report=_SnapshotReport.model_validate(snapshot_report)
                    if snapshot_report is not None
                    else None,
                ),
            )
        )
    return records
