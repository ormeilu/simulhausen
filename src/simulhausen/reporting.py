"""Result collection and reports: terminal summary, markdown (PR/MR comment), JSON."""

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

from simulhausen._answer_card import answer_card, exchange, exchange_lines, reference_lines, review_explanation
from simulhausen._comment_budget import MAX_COMMENT_CASES, CommentBudget, comment_max_bytes
from simulhausen._report_locale import ReportMessages
from simulhausen._review import ReviewCase, review_cases
from simulhausen._snapshot_report import (
    snapshot_details,
    snapshot_diagnosis,
    snapshot_stage,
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

    from simulhausen.diff import ReportDiff, ScenarioDelta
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
    "with_artifact_link",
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

_MD_STATUS = {
    ScenarioStatus.PASS: "✅ PASS",
    ScenarioStatus.FAIL: "❌ FAIL",
    ScenarioStatus.WARN: "⚠️ WARN",
}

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


def _execution_error(result: ScenarioResult) -> str | None:
    """Snapshot assertions also contribute to failure_reason, but have their own verdicts."""
    report = result._snapshot_report
    return report.failure_reason if report is not None else result.failure_reason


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
        script_errors=sum(1 for r in results if not r.harness_error and _execution_error(r)),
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
    if gate.total:
        lines.append(
            msg(
                "Verification: {verified}/{total} cases (min_verification={minimum:g})",
                verified=gate.verified,
                total=gate.total,
                minimum=gate.min_verification,
            )
        )
    if gate.ordinary_verified:
        lines.append(
            msg(
                "Ordinary scenarios: {passed}/{verified} verified cases passed "
                "(fail_below={fail:g}, warn_below={warn:g})",
                passed=gate.ordinary_passed,
                verified=gate.ordinary_verified,
                fail=gate.fail_below,
                warn=gate.warn_below,
            )
        )
    return lines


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
    """Show one example per affected case, then the run totals and decision."""
    from simulhausen._console_report import print_console

    print_console(records, gate=gate, locale=locale)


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
    return budget.take(f"\n[{msg('Open CI job')}](<{url}>)\n") if url else ""


def with_artifact_link(comment: str, url: str, *, locale: str = "en", max_bytes: int | None = None) -> str:
    """Append the archive link after CI uploads it, only if the whole footer fits."""
    msg = ReportMessages(locale)
    target = _comment_url(url)
    if not target:
        return comment
    linked = f"{comment.rstrip()}\n\n[{msg('Download report and attempt files')}](<{target}>)\n"
    return linked if len(linked.encode()) <= comment_max_bytes(max_bytes, locale=locale) else comment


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
            return f" · [{msg('View attempt')}](<{url}>)", identifier
    return (identifier,)


def to_comment(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None = None,
    comparison: ReportDiff | None = None,
    export_policy: EvidenceExportPolicy | None = None,
    locale: str = "en",
    max_bytes: int | None = None,
    include_answers: bool = False,
    full_report_url: str = "",
) -> str:
    """Bounded review note. Opt in to dialogue only for reports intended for this audience.

    An export policy always produces an anonymous note, even with include_answers.
    """
    return _render_comment(
        records,
        gate=gate,
        comparison=comparison,
        anonymous=export_policy is not None,
        locale=locale,
        max_bytes=max_bytes,
        include_answers=include_answers,
        full_report_url=full_report_url,
    )


def _review_reason(case: ReviewCase, msg: ReportMessages, *, anonymous: bool) -> str:
    from simulhausen.diff import _CASE_REASONS

    decision = case.decision
    if decision and decision.status != "pass":
        if decision.critical and decision.status == "unverified":
            return msg("Critical case unverified")
        if decision.reason in _CASE_REASONS:
            return msg.text(decision.reason)
        return msg("Case requires review") if anonymous else _comment_text(decision.reason)
    if case.failed and case.passed:
        return msg("Mixed results")
    if case.failed:
        return "FAIL"
    return "WARN"


@dataclass
class _ReviewEntry:
    """The same case in a full note and in a byte-limited digest."""

    name: str
    tags: str
    diagnosis: str
    evidence: str
    context: str
    link: tuple[str, ...]

    def full(self) -> str:
        title = f"**{self.name}**"
        if self.tags:
            title += " · " + self.tags
        return "\n\n".join(filter(None, (title, self.diagnosis, self.evidence)))

    def digest(self) -> tuple[str, ...]:
        bare = f"- **{self.name}**"
        line = f"{bare} · {self.tags}" if self.tags else bare
        if self.diagnosis:
            return f"{line}  \n  {self.diagnosis}", f"{bare}  \n  {self.diagnosis}", line, bare
        return (*(line + ref for ref in self.link if ref), line, bare)


def _review_entry(
    case: ReviewCase,
    delta: ScenarioDelta | None,
    msg: ReportMessages,
    *,
    index: int,
    anonymous: bool,
    artifact_dirs: frozenset[str],
    include_answers: bool,
    single: bool,
) -> _ReviewEntry:
    attempt = case.example
    # Node parameters can contain prompts or arguments, even in a public CI job.
    node = case.test_id.partition("[")[0] if case.test_id and not anonymous else ""
    if anonymous:
        name = msg("Case {index}", index=index)
    elif delta and delta.scenario_id:
        name = _comment_id(delta.scenario_id)
    elif case.name:
        name = _comment_text(case.name[:79] + "…" if len(case.name) > 80 else case.name)
    else:
        name = _comment_id(node) if node else msg("(no scenario recorded)")

    reason = _review_reason(case, msg, anonymous=anonymous)
    change = ""
    if delta:
        change = delta._change(msg)
        if (
            delta.base
            and delta.head
            and delta.base.judged > 1
            and delta.head.judged > 1
            and not (delta.base.warned or delta.head.warned)
        ):
            change = msg(
                "Successful attempts: {before} → {after}",
                before=f"{delta.base.passed}/{delta.base.judged}",
                after=f"{delta.head.passed}/{delta.head.judged}",
            )
        if delta.outcome != "Unchanged":
            reason = msg.text(delta.outcome)
        elif case.failed and not case.passed and delta.base and delta.base.failed:
            reason = msg("Still failing")
    if case.decision and case.decision.critical and case.decision.status != "pass":
        reason = _review_reason(case, msg, anonymous=anonymous)

    context = []
    if not anonymous and delta and delta.scenario_id:
        identifier = " / ".join(_comment_id(value) for value in (delta.scenario_id, delta.source_id) if value)
        context.append(f"{msg.text(delta.outcome)}: {identifier}")
    elif node:
        context.append(_comment_id(node))
    if case.decision and case.failed and not case.decision.critical and len(case.attempts) > 1:
        threshold = msg(
            "Passed {passed}/{judged} (minimum {minimum:g}%)",
            passed=case.passed,
            judged=case.passed + case.failed,
            minimum=100 * case.decision.trial_pass_rate,
        )
        if change:
            context.append(threshold)
        else:
            change = threshold
    if attempt and attempt.trial and attempt.trials:
        context.append(msg("Trial {number} of {total}", number=attempt.trial, total=attempt.trials))
    directory = attempt.artifact_dir if attempt else None
    attempt_id = attempt.attempt_id if attempt else delta.attempt_id if delta else None
    refs = _comment_attempt(
        attempt_id, directory if not anonymous or directory in artifact_dirs else None, msg, opaque_only=anonymous
    )
    ref = refs[0]
    if ref:
        if context:
            context[-1] += ref
        else:
            context.append(ref.removeprefix(" · ").strip())
    if delta and (basis := delta._basis_note(msg)):
        context.append(basis)

    diagnosis = evidence = ""
    if not anonymous and attempt and attempt.status is ScenarioStatus.FAIL:
        if story := attempt._snapshot_report:
            for check in story.checks:
                if text := snapshot_diagnosis(check, msg):
                    diagnosis = f"**{_comment_text(text)}**"
                    break
        elif include_answers and (pair := exchange(attempt)):
            explanation, checks = review_explanation(attempt, msg)
            diagnosis = explanation
            context.extend(checks)
            answers = "\n".join(exchange_lines(pair, msg, delta)).rstrip()
            evidence = answers if single and len(answers) <= 800 else _disclosure(msg("Review answer"), answers)
            if reference := attempt.answer_reference:
                evidence += "\n\n" + "\n".join(reference_lines(reference, msg)).rstrip()

    # Keep one label for the transition when the attempt counts tell the story.
    if delta and delta.outcome == "Newly failing" and change and not (case.decision and case.decision.critical):
        reason = ""
    if reason in {"FAIL", msg("Below trial pass threshold")} and diagnosis and single and (change or case.decision):
        reason = ""
    if delta and "changed" in delta.basis.values() and reason != msg("Basis changed"):
        reason = " · ".join(filter(None, [reason, msg("Basis changed")]))
    tags = " · ".join(filter(None, [reason, change]))
    if not single and context and not (delta and delta.scenario_id):
        context.insert(0, f"**{name}**")
    return _ReviewEntry(name, tags, diagnosis, evidence, "  \n".join(context), refs)


def _disclosure(caption: str, content: str) -> str:
    return f"<details><summary>{caption}</summary>\n\n{content.strip()}\n\n</details>"


def _policy_notes(gate: GateDecision, msg: ReportMessages, *, anonymous: bool) -> list[str]:
    from simulhausen.diff import _POLICY_REASONS

    notes = []
    if gate.pytest_exit_code_before_gate:
        notes.append(msg("Pytest exit code before gate: {code}", code=gate.pytest_exit_code_before_gate))
    for reason in gate.reasons:
        if reason.startswith("Critical scenario ") or reason == "All gate thresholds met":
            continue
        if reason == "Verification coverage below min_verification":
            notes.append(
                msg(
                    "Verified {verified}/{total} cases (minimum {minimum:g}%)",
                    verified=gate.verified,
                    total=gate.total,
                    minimum=100 * gate.min_verification,
                )
            )
        elif reason in {"Ordinary pass rate below fail_below", "Ordinary pass rate below warn_below"}:
            limit = gate.fail_below if gate.status == "fail" else gate.warn_below
            notes.append(
                msg(
                    "Ordinary cases: {passed}/{total} passed (minimum {minimum:g}%)",
                    passed=gate.ordinary_passed,
                    total=gate.ordinary_verified,
                    minimum=100 * limit,
                )
            )
        elif reason in _POLICY_REASONS:
            notes.append(msg.text(reason))
        elif not anonymous:
            notes.append(_comment_text(reason))
    return notes


def _render_comment(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None,
    comparison: ReportDiff | None,
    anonymous: bool,
    locale: str,
    artifact_dirs: frozenset[str] = frozenset(),
    max_bytes: int | None = None,
    include_answers: bool = False,
    full_report_url: str = "",
) -> str:
    msg = ReportMessages(locale)
    budget = CommentBudget(max_bytes, locale=locale)
    cases = review_cases(records, gate)
    affected = [case for case in cases if case.needs_review]
    title = msg("Suite gate: {status}", status=gate.status.upper()) if gate else msg("Simulation results")
    if gate and gate.pytest_exit_code_before_gate:
        title = msg("pytest failed") + " · " + title
    policy = _policy_notes(gate, msg, anonymous=anonymous) if gate else []
    if cases and not affected and not policy and not comparison:
        scope = msg("Cases passed: {count}", count=len(cases))
        if len(cases) == 1 and not anonymous and (name := cases[0].name):
            scope += " · " + _comment_id(name)
        heading = budget.take(f"{REPORT_MARKER}\n## {title} · {scope}\n", f"{REPORT_MARKER}\n## {title}\n")
        return heading + _comment_job(budget, msg)

    heading = budget.take(f"{REPORT_MARKER}\n## {title}\n")
    totals = msg(
        "Attempts: {passed} PASS, {failed} FAIL, {warned} WARN.",
        passed=sum(c.passed for c in cases),
        failed=sum(c.failed for c in cases),
        warned=sum(c.warned for c in cases),
    )
    if not cases:
        totals = ""
    # Match the current, potentially release-specific ID after diff_reports has joined source UUIDs.
    deltas = comparison.deltas if comparison else []
    by_case = {(d.test_id, d.name): d for d in deltas if d.head is not None}
    rows = [(c, by_case.pop((c.test_id, c.name or ""), None)) for c in affected]
    # Preserve severity first, then surface new problems ahead of existing ones.
    rows.sort(key=lambda pair: (pair[0].priority(), pair[1] is None or pair[1].outcome == "Unchanged"))
    rows.extend(
        (ReviewCase(d.test_id, d.name), d)
        for d in deltas
        if d.outcome != "Unchanged" and (d.head is None or (d.test_id, d.name) in by_case)
    )
    # Build the complete audience-safe comment first. A disclosure saves screen space,
    # never bytes. Stop collecting evidence as soon as the full note cannot fit.
    entries: list[_ReviewEntry] = []
    size = 0
    limit = comment_max_bytes(max_bytes, locale=locale)
    for i, (case, delta) in enumerate(rows, 1):
        entry = _review_entry(
            case,
            delta,
            msg,
            index=i,
            anonymous=anonymous,
            artifact_dirs=artifact_dirs,
            include_answers=include_answers,
            single=len(rows) == 1,
        )
        entries.append(entry)
        size += len(entry.full().encode()) + len(entry.context.encode())
        if size > limit and i >= MAX_COMMENT_CASES:
            break

    job_url = _comment_url(_ci_job_url())
    job = f"[{msg('Open CI job')}](<{job_url}>)" if job_url else ""
    if len(entries) == len(rows):
        full_heading = heading
        primary = [entry.full() for entry in entries[:MAX_COMMENT_CASES]]
        if extra := entries[MAX_COMMENT_CASES:]:
            primary.append(
                _disclosure(msg("More cases ({count})", count=len(extra)), "\n\n".join(e.full() for e in extra))
            )
        context = [entry.context for entry in entries if entry.context]
        if len(entries) == 1:
            entry = entries[0]
            failed = (
                (gate.pytest_exit_code_before_gate or gate.status == "fail")
                if gate
                else any(c.failed for c in affected)
            )
            icon = "❌" if failed else "⚠️" if affected or (gate and gate.status == "warn") else "✅"
            status = " · ".join(filter(None, [f"**{title}**", entry.tags]))
            full_heading = f"{REPORT_MARKER}\n## {icon} {entry.name}"
            primary = [status, entry.diagnosis, entry.evidence]
            if len(cases) > 1:
                primary.append(totals)
            elif totals:
                context.append(totals)
            context.extend(policy)
        else:
            primary.extend([totals, *policy])
        caption = msg("Run details")
        if comparison:
            context.append(f"### {msg('Compared with baseline')}\n\n{comparison.summary(locale=locale)}")
            if any("changed" in d.basis.values() for d in deltas):
                caption = msg("Run details · comparison conditions changed")
            elif any("unknown" in d.basis.values() for d in deltas):
                caption = msg("Run details · comparison conditions incomplete")
            ordered = [d for _, d in rows if d is not None]
            ordered.extend(d for d in by_case.values() if d.outcome == "Unchanged")
            timings = comparison._latency_rows(msg, encode=_comment_id, anonymous=anonymous, compact_order=ordered)
            if timing := "\n".join("- " + msg("Median reply latency: {comparison}", comparison=t) for t in timings):
                context.append(f"**{msg('Median target reply latency')}**\n\n{timing}")
        if context:
            primary.append(_disclosure(caption, "\n\n".join(context)))
        complete = "\n\n".join(section.strip() for section in [full_heading, *primary, job] if section) + "\n"
        if len(complete.encode()) > limit:
            for entry in entries[:MAX_COMMENT_CASES]:
                if len(entry.link) == 2:
                    complete = complete.replace(entry.link[0], entry.link[1], 1)
        if len(complete.encode()) <= limit:
            return complete

    # Digest: reserve the destination and an explicit omission notice before the cases.
    url = _comment_url(full_report_url)
    destination = f"[{msg('Full report')}](<{url}>)" if url else job
    notice = msg("Shortened report")
    totals = budget.take(f"\n{totals}\n") if len(rows) != 1 and totals else ""
    if entries:
        # A long artifact URL must never displace the first diagnosis.
        first = entries[0].digest()
        preserve = min(len(first[0].encode()), 220) + 2
        if limit - len((heading + totals + notice + destination).encode()) < preserve:
            destination = ""
    footer = budget.take(f"\n{notice} · {destination}\n") if destination else budget.take(f"\n{notice}\n")
    detail = budget.take_cases(
        [entry.digest() for entry in entries[:MAX_COMMENT_CASES]],
        total=len(rows),
        omitted=lambda count: msg("{count} additional cases in the full report", count=count),
    )
    if len(rows) == 1 and detail:
        return heading + detail + footer
    gate_info = "".join(budget.take(f"\n{note}\n") for note in policy)
    return heading + detail + gate_info + totals + footer


def _markdown_case(
    case: ReviewCase,
    example: ScenarioResult | None,
    msg: ReportMessages,
    redact: Callable[[str], str],
    delta: ScenarioDelta | None,
) -> list[str]:
    """Introduce a case with its representative attempt, keeping their outcomes distinct."""
    from simulhausen.diff import _CASE_REASONS

    decision = case.decision
    name = _label(example, msg) if example else case.name or msg("(no scenario recorded)")
    status = _MD_STATUS[example.status] if example else _MD_STATUS[ScenarioStatus.WARN]
    if decision and decision.status == "unverified" and (not example or example.success):
        status = "⚠️ " + msg("UNVERIFIED")
    title = f"### {status} · <b>{_comment_text(redact(name))}</b>"
    if decision and decision.critical:
        title += f" · {msg('critical')}"
    if case.failed and case.passed:
        title += f" · {msg('Mixed results')}"
    lines = [title, ""]
    context = []
    if case.test_id and not example:
        context.append(f"<code>{_comment_text(redact(case.test_id))}</code>")
    if len(case.attempts) > 1 and (not delta or (case.passed and case.failed)):
        context.append(
            msg(
                "Attempts: {passed} PASS, {failed} FAIL, {warned} WARN.",
                passed=case.passed,
                failed=case.failed,
                warned=case.warned,
            )
        )
    if decision and (not example or decision.status != example.status or decision.reason not in _CASE_REASONS):
        reason = redact(decision.reason)
        if reason == decision.reason and reason in _CASE_REASONS:
            reason = redact(msg.text(reason))
        context.append(
            msg(
                "Case decision: {status} ({reason})",
                status=msg.text(decision.status.upper()),
                reason=_inline_text(reason),
            )
        )
        if decision.reason in {"Below trial pass threshold", "Trial pass threshold met"} and len(case.attempts) > 1:
            context.append(msg("Required pass rate: {rate:g}%", rate=decision.trial_pass_rate * 100))
        if decision.missing:
            context.append(msg("Missing attempts: {count}", count=decision.missing))
    if context:
        lines += ["  \n".join(context), ""]
    if delta is not None:
        change = delta._change(msg)
        lines += [f"**{msg('Compared with baseline')}** · {_inline_text(redact(change))}"]
        if note := delta._basis_note(msg):
            lines += ["", f"_{_inline_text(redact(note))}_"]
        lines.append("")
    return lines


def _markdown_attempt(
    result: ScenarioResult,
    msg: ReportMessages,
    redactor: _Redactor | None,
    *,
    featured: bool = False,
    delta: ScenarioDelta | None = None,
    test_id: str | None = None,
) -> list[str]:
    """Show the problem once, with the full set of checks and transcript one disclosure away."""
    redact = redactor.text if redactor is not None else str
    reasoning = redactor.reasoning if redactor is not None else str
    dialogue = redactor.dialogue if redactor is not None else str
    visible: list[str] = []
    details: list[str] = []
    if test_id:
        details += [f"<code>{_comment_text(redact(test_id))}</code>", ""]
    if result.attempt_id:
        identifier = f"<code>{_comment_text(redact(result.attempt_id))}</code>"
        details += [msg("attempt {identifier}", identifier=identifier), ""]
    if error := _execution_error(result):
        target = visible if featured else details
        target.extend(_failure_block(redact(error), msg, harness_error=result.harness_error))
    card = []
    if featured and result.status is ScenarioStatus.FAIL:
        card = answer_card(result, msg, delta=delta, redactor=redactor)
        visible += card
    if result.reasoning:
        target = visible if featured and not card and not result.verdicts and not error else details
        target += [f"**{msg('Judge summary')}:** _{_inline_text(reasoning(result.reasoning))}_", ""]
    if result.judge_score is not None:
        score = result.judge_score
        score_reason = f" (_{_inline_text(reasoning(score.reasoning))}_)" if score.reasoning else ""
        score_display = msg("{score}/10 (threshold {threshold})", score=score.raw_score, threshold=score.threshold)
        mark = _MD_MARK["passed" if score.passed else "failed"]
        details += [f"**{msg('Judge score')}:** {mark} {score_display}{score_reason}", ""]
        if featured and not score.passed and (not card or result.failed_criteria):
            visible += [f"**{msg('Judge score')}:** {score_display}{score_reason}", ""]

    report = result._snapshot_report
    snapshots = {check.number + report.criterion_count: check for check in report.checks} if report else {}
    stages: list[tuple[int, str]] = []
    criteria: list[str] = []
    problems: list[str] = []
    for index, verdict in enumerate(result.verdicts, 1):
        mark = _MD_MARK[verdict.status]
        if (snapshot := snapshots.get(index)) is not None:
            title = snapshot_title(snapshot, msg, markdown=True, redact=redact)
            where = " " + msg("(script[{step}])", step=snapshot.step) if snapshot.step is not None else ""
            values = snapshot_details(snapshot, verdict.passed, msg, markdown=True, redactor=redactor)
            criteria += [f"- {mark} {title}{where}", *values]
            stage = None if redactor else snapshot_stage(snapshot, verdict.status, msg)
            if stage and snapshot.capture_step is not None:
                line = f"- {mark} {stage}"
                if verdict.failed and values:
                    line += " " + values[0].removeprefix("  - ")
                stages.append((snapshot.capture_step, line))
            elif not verdict.passed:
                problems += [f"- {mark} {title}", *values[:1]]
        else:
            criterion = _inline_text(redact(verdict.criterion))
            explanation = reasoning(verdict.reasoning)
            criteria.append(f"- {mark} {criterion}: _{_inline_text(explanation)}_")
            if featured and not verdict.passed and not (card and verdict.failed):
                if len(explanation) > FAILURE_REASON_LIMIT:
                    explanation = explanation[:FAILURE_REASON_LIMIT] + msg("… (truncated)")
                problems.append(f"- {mark} {criterion}: _{_inline_text(explanation)}_")
    if stages:
        target = visible if featured else details
        target += [f"**{msg('What happened')}**", "", *(line for _, line in sorted(stages, key=lambda s: s[0])), ""]
    if featured and problems:
        visible += [*problems, ""]
    if criteria:
        details += [f"**{msg('Criteria')}:**", *criteria]
    if result.tool_calls:
        details += [
            "",
            f"**{msg('Tools')}:** " + " → ".join(f"`{_inline_text(redact(name))}`" for name in result.tool_calls),
        ]
    if result.usage:
        details += ["", f"**{msg('Agent usage')}:** {_usage_text(result.usage, msg)}"]
    details.extend(target_timing_lines(result.target_calls, msg, redact=redact, replayed=result.target_calls_replayed))
    if history := _chat_history(result.messages, redact=redact, dialogue=dialogue):
        ticks = max((len(run) for run in re.findall(r"`{3,}", history)), default=2)
        fence = "`" * (ticks + 1)
        details += ["", f"**{msg('Dialogue')}:**", "", fence + "text", history, fence]
    if not details:
        return visible
    turns = msg("{count} turn(s)", count=result.turns)
    count = _criteria_count(result) if result.verdicts else "—"
    return [
        *visible,
        "<details>",
        f"<summary>{_MD_STATUS[result.status]} ({count}) · "
        f"<b>{_inline_text(redact(_label(result, msg)))}</b> · {turns}</summary>",
        "",
        *details,
        "",
        "</details>",
        "",
    ]


def to_markdown(
    records: list[ScenarioRecord],
    *,
    gate: GateDecision | None = None,
    export_policy: EvidenceExportPolicy | None = None,
    comparison: ReportDiff | None = None,
    locale: str = "en",
) -> str:
    """Detailed Markdown for GitHub and GitLab, with one example per affected case."""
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
    stats = summarize(records)
    title = (
        msg("Suite gate: {status}", status=gate.status.upper())
        if gate
        else f"{msg('Simulations')}: PASS {stats.passed} / FAIL {stats.failed} · WARN {stats.warned}"
    )
    if gate and gate.pytest_exit_code_before_gate:
        title = msg("pytest failed") + " · " + title
    lines = [REPORT_MARKER, f"## {title}", ""]
    policy_details = []
    if gate:
        if gate.pytest_exit_code_before_gate:
            lines += [msg("Pytest exit code before gate: {code}", code=gate.pytest_exit_code_before_gate), ""]
        for reason, line in zip(gate.reasons, _gate_reasons(gate, msg, redact), strict=True):
            # Each critical case already leads with its decision and the failed check below.
            target = policy_details if reason.startswith(("Critical scenario ", "Ordinary pass rate below ")) else lines
            target.append(f"- {_md_escape(_inline_text(line))}")
        if lines[-1]:
            lines.append("")
    if not stats.judged:
        lines += [msg("Pass rate unavailable. No attempts were judged."), ""]
    cases = review_cases(records, gate)
    deltas = {(d.test_id, d.name): d for d in comparison.deltas if d.head is not None} if comparison else {}
    remaining = []
    for case in cases:
        example = case.example
        if case.needs_review or len(cases) == 1:
            delta = deltas.get((case.test_id, case.name))
            lines += _markdown_case(case, example, msg, redact, delta)
            if example:
                lines += _markdown_attempt(example, msg, redactor, featured=True, delta=delta, test_id=case.test_id)
                attempts = case.attempts.copy()
                attempts.remove(example)
                remaining.extend(attempts)
        else:
            remaining.extend(case.attempts)
    if gate and len(cases) != 1:
        lines += [
            msg(
                "Attempts: {passed} PASS, {failed} FAIL, {warned} WARN.",
                passed=stats.passed,
                failed=stats.failed,
                warned=stats.warned,
            ),
            "",
        ]
    if job_url := _ci_job_url():
        lines += [msg("CI job: {url}", url=job_url), ""]
    if gate is not None:
        lines += [
            f"<details><summary>{msg('Case decisions')}</summary>",
            "",
            *policy_details,
            *(f"- {_md_escape(_inline_text(line))}" for line in _gate_summary(gate, msg)),
            *(f"- {_md_escape(_inline_text(line))}" for line in _case_lines(gate, msg, redact)),
            "",
            "</details>",
            "",
        ]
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
            f"| {_criteria_count(result) if result.verdicts else '—'} "
            f"| {result.turns} | {msg('{seconds:.1f}s', seconds=result.total_time)} | {tools} |"
        )
    lines += ["", "</details>", ""]

    if remaining:
        lines += ["<details>", f"<summary>🔍 <b>{msg('Detailed results')}</b> ({len(remaining)})</summary>", ""]
        for result in remaining:
            lines += _markdown_attempt(result, msg, redactor)
        lines += ["</details>", ""]

    if comparison:
        lines += ["### " + msg("Compared with baseline"), "", comparison.summary(locale=locale), ""]
        if note := comparison._basis_summary(msg):
            lines += [note, ""]
        if timing := comparison.latency_markdown(msg, anonymous=redactor is not None):
            lines += [
                f"<details><summary>{msg('Median target reply latency')}</summary>",
                "",
                msg("Reply times do not affect the suite gate."),
                "",
                *timing[2:],
                "</details>",
                "",
            ]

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
        f"<details><summary>📊 {msg('Summary')}</summary>",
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
            )
            if stats.judged
            else "—",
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
            )
            if stats.criteria_total
            else "—",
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
    lines += ["", "</details>", ""]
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
        | (
            {"_answer_reference": record.result.answer_reference.model_dump(mode="json")}
            if _snapshot_details and record.result.answer_reference is not None
            else {}
        )
        for record in records
    ]


def _optional_str(value: object) -> str | None:
    return str(value) if value is not None else None


def deserialize_records(payload: list[dict[str, Any]]) -> list[ScenarioRecord]:
    """Rebuild records received from a pytest-xdist worker."""
    from simulhausen.types import AnswerReference

    records: list[ScenarioRecord] = []
    for item in payload:
        judge_score = item.get("judge_score")
        snapshot_report = item.get("_snapshot_report")
        answer_reference = item.get("_answer_reference")
        usage, trial, trials = item.get("usage"), item.get("trial"), item.get("trials")
        messages: list[Message] = []
        for raw in item.get("messages") or []:
            message: Message = {
                "role": "assistant" if raw["role"] == "assistant" else "user",
                "content": str(raw["content"]),
            }
            # A background event must not turn into a user question on the controller.
            if raw.get("kind") in ("message", "event"):
                message["kind"] = raw["kind"]
            messages.append(message)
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
                    answer_reference=AnswerReference.model_validate(answer_reference)
                    if answer_reference is not None
                    else None,
                ),
            )
        )
    return records
