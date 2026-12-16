"""Compare observed outcomes and the basis used to obtain them.

One run of LLM-judged scenarios says how the agent does today. A change to
the agent, its prompt or its model is judged against the run before it::

    simulhausen report diff reports/main.json reports/pr.json --md reports/diff.md --fail-on-regression

Scenarios are matched by published source identity or by test ID and name.
A case going from 4/5 to 3/5 judged trials shows a pass-rate decline of 20
points. ``tolerance`` controls how much movement counts.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from statistics import median
from typing import TYPE_CHECKING, Any, Literal

from simulhausen._answer_card import exchange_lines, read_exchange
from simulhausen._comment_budget import CommentBudget
from simulhausen._report_locale import ReportMessages
from simulhausen.reporting import _comment_attempt, _comment_id, _comment_job, _comment_text
from simulhausen.types import Usage

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from pathlib import Path

    from simulhausen._answer_card import Exchange

__all__ = ["DIFF_MARKER", "ReportDiff", "ScenarioDelta", "ScenarioSide", "diff_reports", "load_report"]

# Hidden marker at the top of the markdown diff, like the report's own marker.
DIFF_MARKER = "<!-- simulhausen-diff -->"

_EPSILON = 1e-9

# - regressed / improved: the pass rate moved by more than the tolerance;
# - unchanged: both runs have a verdict and the pass rate held;
# - new / removed: the scenario is in one run only;
# - unverified: the head run has no verdict (every trial WARN), so nothing can be said;
# - verified: the base run had no verdict and the head run has one.
type DeltaKind = Literal["regressed", "improved", "unchanged", "new", "removed", "unverified", "verified"]
type _BasisStatus = Literal["same", "changed", "unknown"]
type _CaseKey = tuple[str | None, str | None]

_KINDS: tuple[DeltaKind, ...] = ("regressed", "improved", "unchanged", "new", "removed", "unverified", "verified")
_SUMMARY_LABELS = {
    "Newly failing": "{count} newly failing",
    "Fixed": "{count} fixed",
    "Pass rate fell": "{count} with a lower pass rate",
    "Pass rate rose": "{count} with a higher pass rate",
    "Gate decision changed": "{count} with a gate change",
    "New": "{count} new",
    "Removed": "{count} removed",
    "Unverified": "{count} unverified",
    "Verified": "{count} verified",
    "Basis changed": "{count} with a changed basis",
    "Unchanged": "{count} unchanged",
}
_OUTCOMES = tuple(_SUMMARY_LABELS)
_BASIS_FIELDS = {
    "scenario": ("scenario",),
    "criteria": ("criteria", "criteria_providers", "criteria_versions"),
    "judge": ("judge",),
    "inputs": ("input_config", "inputs"),
}
_STATUSES = {"pass", "fail", "warn", "unverified"}
_ATTEMPT_PRIORITY = {"pass": 0, "warn": 1, "fail": 2}
_POLICY_REASONS = {
    "Required suite release unavailable (unverified)",
    "Incomplete pinned verification: the scheduled attempts were not executed exactly once",
    "No scenarios verified",
    "Verification coverage below min_verification",
    "Ordinary pass rate below fail_below",
    "Ordinary pass rate below warn_below",
}
_CASE_REASONS = {
    "Critical product failure",
    "Insufficient judged attempts",
    "No attempts recorded",
    "Pinned attempt inventory incomplete or repeated",
    "Trial pass threshold met",
    "Below trial pass threshold",
}


def _attempt_status(attempt: Mapping[str, Any]) -> str:
    return str(attempt.get("status") or ("pass" if attempt.get("success") else "fail")).lower()


@dataclass
class ScenarioSide:
    """One scenario in one report, its trials folded together."""

    passed: int = 0
    failed: int = 0
    warned: int = 0
    turns: int = 0
    total_time: float = 0.0
    usage: Usage | None = None
    # Why it did not pass, first trial that says: failed criteria and the failure reason.
    failed_criteria: list[str] = field(default_factory=list)
    failure_reason: str | None = None
    # Private presentation evidence. Keep it out of repr, JSON and ordinary CI comments.
    passing_answers: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    failed_exchange: Exchange | None = field(default=None, repr=False, compare=False)

    @property
    def judged(self) -> int:
        return self.passed + self.failed

    @property
    def pass_rate(self) -> float | None:
        """PASS / (PASS + FAIL) from 0 to 1; ``None`` when no trial was judged."""
        return self.passed / self.judged if self.judged else None

    @property
    def label(self) -> str:
        """``PASS``, ``FAIL`` or ``WARN`` for one run; ``3/5 passed`` for trials."""
        return self._label(ReportMessages("en"))

    def _label(self, msg: ReportMessages) -> str:
        runs = self.judged + self.warned
        if runs == 1:
            return "PASS" if self.passed else "FAIL" if self.failed else "WARN"
        text = (
            msg("{passed}/{judged} passed", passed=self.passed, judged=self.judged)
            if self.judged
            else msg("not verified")
        )
        return f"{text} (+{self.warned} WARN)" if self.warned and self.judged else text

    def add(self, scenario: Mapping[str, Any]) -> None:
        status = _attempt_status(scenario)
        if status == "pass":
            self.passed += 1
            if pair := read_exchange(scenario.get("messages")):
                self.passing_answers.setdefault(pair.question, pair.answer)
        elif status == "warn":
            self.warned += 1
        else:
            self.failed += 1
            if self.failed == 1:
                self.failed_exchange = read_exchange(scenario.get("messages"))
        self.turns += int(scenario.get("turns") or 0)
        self.total_time += float(scenario.get("total_time") or 0.0)
        usage = scenario.get("usage")
        if isinstance(usage, dict):
            read = Usage.from_dict(usage)
            self.usage = read if self.usage is None else self.usage + read
        if status != "pass":
            for verdict in scenario.get("verdicts") or []:
                criterion = str(verdict.get("criterion") or "")
                if verdict.get("status") == "failed" and criterion not in self.failed_criteria:
                    self.failed_criteria.append(criterion)
            if self.failure_reason is None and scenario.get("failure_reason"):
                self.failure_reason = str(scenario["failure_reason"])


@dataclass(frozen=True)
class _ReplyLatencySide:
    replies: int
    median_ns: int | float | None

    def label(self, msg: ReportMessages) -> str:
        if self.median_ns is None:
            return msg("no completed replies")
        return msg("{median} (n={count})", median=_latency_time(self.median_ns, msg), count=self.replies)


@dataclass(frozen=True)
class _ReplyLatency:
    participant: str
    base: _ReplyLatencySide | None
    head: _ReplyLatencySide | None

    @property
    def delta_ns(self) -> int | float | None:
        old = self.base.median_ns if self.base else None
        new = self.head.median_ns if self.head else None
        return new - old if old is not None and new is not None else None

    @property
    def delta_percent(self) -> float | None:
        old = self.base.median_ns if self.base else None
        change = self.delta_ns
        return change / old * 100 if old and change is not None else None

    def label(self, msg: ReportMessages) -> str:
        before = self.base.label(msg) if self.base else msg("unmeasured")
        after = self.head.label(msg) if self.head else msg("unmeasured")
        comparison = f"{before} → {after}"
        if (change := self.delta_ns) is None:
            return comparison
        if change and abs(change) < 500:
            # At the displayed precision the difference rounds to zero milliseconds.
            return comparison
        difference = _latency_time(change, msg, signed=True)
        if (percent := self.delta_percent) is not None:
            difference = msg("{change}, {percent:+.1f}%", change=difference, percent=percent)
        detail = f"{comparison} ({difference})"
        if change > 0:
            return msg("{detail} · slower", detail=detail)
        if change < 0:
            return msg("{detail} · faster", detail=detail)
        return msg("{detail} · unchanged", detail=detail)

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "delta_ns": self.delta_ns, "delta_percent": self.delta_percent}


def _latency_time(nanoseconds: int | float, msg: ReportMessages, *, signed: bool = False) -> str:
    milliseconds = nanoseconds / 1_000_000
    spec = "+,.3f" if signed else ",.3f"
    return msg("{value} ms", value=msg.number(milliseconds, spec))


@dataclass
class ScenarioDelta:
    """One scenario across the two reports."""

    name: str
    test_id: str | None
    kind: DeltaKind
    base: ScenarioSide | None
    head: ScenarioSide | None
    basis: dict[str, _BasisStatus] = field(default_factory=dict)
    scenario_id: str | None = None
    source_id: str | None = None
    attempt_id: str | None = None
    base_gate: str | None = None
    head_gate: str | None = None
    gate_reason: str | None = None
    artifact_dir: str | None = None
    target_latency: list[_ReplyLatency] = field(default_factory=list)
    shared_target_measurements: int = 0

    @property
    def change(self) -> str:
        """``PASS → FAIL``, ``4/5 passed → 2/5 passed``, ``new: FAIL``."""
        return self._change(ReportMessages("en"))

    def _change(self, msg: ReportMessages) -> str:
        if self.base is None:
            return msg("new: {result}", result=self.head._label(msg)) if self.head else msg("new")
        if self.head is None:
            return msg("removed (was {result})", result=self.base._label(msg))
        return f"{self.base._label(msg)} → {self.head._label(msg)}"

    @property
    def outcome(self) -> str:
        if self.base is None or self.head is None:
            return self.kind.capitalize()
        if self.base_gate and self.head_gate:
            flip = {("pass", "fail"): "Newly failing", ("fail", "pass"): "Fixed"}
            if outcome := flip.get((self.base_gate, self.head_gate)):
                return outcome
            if self.base_gate != self.head_gate:
                return "Gate decision changed"
        if self.kind == "regressed":
            return "Newly failing" if not self.base.failed else "Pass rate fell"
        if self.kind == "improved":
            return "Fixed" if not self.head.failed else "Pass rate rose"
        if self.kind == "unchanged" and "changed" in self.basis.values():
            return "Basis changed"
        return self.kind.capitalize()

    @property
    def basis_note(self) -> str:
        return self._basis_note(ReportMessages("en"))

    def _basis_note(self, msg: ReportMessages) -> str:
        parts = []
        for status in ("changed", "unknown"):
            fields = ", ".join(
                msg.text(key) if key in _BASIS_FIELDS else key for key, value in self.basis.items() if value == status
            )
            if fields:
                label = msg("Changed") if status == "changed" else msg("Unknown provenance")
                parts.append(f"{label}: {fields}")
        return ". ".join(parts)

    def _display_name(self) -> str:
        return f"{self.name} ({self.source_id})" if self.source_id else self.name

    def _result_label(self, msg: ReportMessages) -> str:
        if self.head_gate is None:
            return self._change(msg)
        before = f"{msg.text(self.base_gate.upper())} → " if self.base_gate else ""
        reason = self.gate_reason
        if reason in _CASE_REASONS:
            reason = msg.text(reason)
        return msg(
            "{change} (gate {status}{reason})",
            change=self._change(msg),
            status=before + msg.text(self.head_gate.upper()),
            reason=f", {reason}" if reason else "",
        )


@dataclass
class _Case:
    name: str
    test_id: str | None
    source: Mapping[str, Any]
    side: ScenarioSide = field(default_factory=ScenarioSide)
    provenance: list[Mapping[str, Any]] = field(default_factory=list)
    attempt_id: str | None = None
    artifact_dir: str | None = None
    attempt_priority: int = -1
    gate_status: str | None = None
    gate_reason: str | None = None
    target_measurements: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    unidentified_target_measurements: dict[str, list[int]] = field(default_factory=dict)

    def add(self, attempt: Mapping[str, Any]) -> None:
        self.side.add(attempt)
        if attempt.get("target_calls_replayed") is not True:
            samples = _target_samples(attempt.get("target_calls"))
            measurement = _string(attempt.get("target_measurement_id"))
            if measurement is None:
                _extend_target_samples(self.unidentified_target_measurements, samples)
            elif measurement != "[omitted]" and not self.target_measurements.get(measurement):
                # Count a recorded target execution at most once per side.
                self.target_measurements[measurement] = samples
        provenance = attempt.get("provenance")
        self.provenance.append(provenance if isinstance(provenance, dict) else {})
        priority = _ATTEMPT_PRIORITY.get(_attempt_status(attempt), _ATTEMPT_PRIORITY["fail"])
        if priority > self.attempt_priority and (attempt_id := _string(attempt.get("attempt_id"))):
            self.attempt_id, self.attempt_priority = attempt_id, priority
            self.artifact_dir = _string(attempt.get("artifact_dir"))

    def fingerprints(self, key: str) -> dict[str, Fraction] | None:
        values = [_string(item.get(key)) for item in self.provenance]
        if not values or None in values:
            return None
        counts = Counter(value for value in values if value is not None)
        return {value: Fraction(count, len(values)) for value, count in counts.items()}


def _string(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _objects(value: object) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _target_samples(calls: object) -> dict[str, list[int]]:
    samples: dict[str, list[int]] = {}
    for call in _objects(calls):
        participant = _string(call.get("participant"))
        elapsed = call.get("elapsed_ns")
        outcome = call.get("outcome")
        # A filtered participant name cannot identify the same target across reports.
        if (
            not participant
            or participant == "[omitted]"
            or outcome not in ("reply", "error")
            or type(elapsed) is not int
        ):
            continue
        if not 0 <= elapsed <= 2**63 - 1:
            continue
        replies = samples.setdefault(participant, [])
        if outcome == "reply":
            replies.append(elapsed)
    return samples


def _extend_target_samples(target: dict[str, list[int]], source: Mapping[str, list[int]]) -> None:
    for participant, samples in source.items():
        target.setdefault(participant, []).extend(samples)


def _target_latency(base: _Case | None, head: _Case | None) -> tuple[list[_ReplyLatency], int]:
    if base is None or head is None:
        return [], 0
    shared = base.target_measurements.keys() & head.target_measurements.keys()

    def measure(case: _Case) -> dict[str, _ReplyLatencySide]:
        samples = {participant: list(values) for participant, values in case.unidentified_target_measurements.items()}
        for measurement, values in case.target_measurements.items():
            if measurement not in shared:
                _extend_target_samples(samples, values)
        return {
            participant: _ReplyLatencySide(len(values), median(values) if values else None)
            for participant, values in samples.items()
        }

    old, new = measure(base), measure(head)
    changes = [
        _ReplyLatency(participant, old.get(participant), new.get(participant))
        for participant in sorted(old.keys() | new.keys())
    ]
    return changes, len(shared)


def _gate(report: Mapping[str, Any]) -> dict[str, Any]:
    gate = report.get("gate")
    return gate if isinstance(gate, dict) else {}


def _status(value: object) -> str | None:
    return value if isinstance(value, str) and value in _STATUSES else None


def _cases(report: Mapping[str, Any]) -> dict[_CaseKey, _Case]:
    suite = report.get("published_suite")
    sources = _objects(suite.get("cases")) if isinstance(suite, dict) else []
    by_test = {_string(source.get("test_id")): source for source in sources if _string(source.get("test_id"))}
    cases: dict[_CaseKey, _Case] = {}

    def find(row: Mapping[str, Any]) -> _Case:
        test_id, name = _string(row.get("test_id")), _string(row.get("name")) or ""
        source = by_test.get(test_id, {})
        source_id = _string(source.get("scenario"))
        key = (source_id, None) if source_id is not None else (test_id, name)
        if key not in cases:
            cases[key] = _Case(name, test_id, source)
        return cases[key]

    for attempt in _objects(report.get("scenarios")):
        find(attempt).add(attempt)
    for source in sources:
        find(source)
    for row in _objects(_gate(report).get("cases")):
        case = find(row)
        case.gate_status = _status(row.get("status"))
        reason = _string(row.get("reason"))
        case.gate_reason = reason if reason in _CASE_REASONS else None
    return cases


def _basis(base: _Case | None, head: _Case | None) -> dict[str, _BasisStatus]:
    if base is None or head is None:
        return {}
    basis: dict[str, _BasisStatus] = {}
    for dimension, keys in _BASIS_FIELDS.items():
        pairs = [(base.fingerprints(key), head.fingerprints(key)) for key in keys]
        if dimension == "scenario":
            for key in ("scenario_sha256", "revision"):
                old, new = _string(base.source.get(key)), _string(head.source.get(key))
                if old and new:
                    declarations = ({old: Fraction(1)}, {new: Fraction(1)})
                    if pairs == [(None, None)]:
                        pairs.clear()
                    pairs.append(declarations)
                    break
        known = [(old, new) for old, new in pairs if old is not None and new is not None]
        if any(old != new for old, new in known):
            basis[dimension] = "changed"
        elif len(known) == len(pairs):
            basis[dimension] = "same"
        else:
            basis[dimension] = "unknown"
    return basis


def _kind(base: ScenarioSide | None, head: ScenarioSide | None, tolerance: float) -> DeltaKind:
    if base is None:
        return "new"
    if head is None:
        return "removed"
    before, after = base.pass_rate, head.pass_rate
    if after is None:
        return "unverified"
    if before is None:
        return "verified"
    # The epsilon keeps a move of exactly the tolerance (0.8 -> 0.6 at 0.2) inside it despite float rounding.
    if after < before - tolerance - _EPSILON:
        return "regressed"
    if after > before + tolerance + _EPSILON:
        return "improved"
    return "unchanged"


def _total_usage(cases: Mapping[_CaseKey, _Case]) -> Usage | None:
    total: Usage | None = None
    for case in cases.values():
        side = case.side
        if side.usage is not None:
            total = side.usage if total is None else total + side.usage
    return total


def _rate(cases: Mapping[_CaseKey, _Case]) -> float | None:
    passed = sum(case.side.passed for case in cases.values())
    judged = sum(case.side.judged for case in cases.values())
    return passed / judged if judged else None


def _percent(rate: float | None) -> str:
    return "-" if rate is None else f"{rate:.0%}"


@dataclass
class ReportDiff:
    """Two reports side by side: per-scenario deltas and the totals of both runs."""

    deltas: list[ScenarioDelta]
    base_pass_rate: float | None
    head_pass_rate: float | None
    base_time: float
    head_time: float
    base_usage: Usage | None
    head_usage: Usage | None
    tolerance: float = 0.0
    base_gate: str | None = None
    head_gate: str | None = None
    head_gate_reasons: tuple[str, ...] = ()

    def of_kind(self, *kinds: DeltaKind) -> list[ScenarioDelta]:
        return [delta for delta in self.deltas if delta.kind in kinds]

    @property
    def regressions(self) -> list[ScenarioDelta]:
        """Declines beyond the tolerance with no known change to the comparison basis."""
        return [delta for delta in self.of_kind("regressed") if "changed" not in delta.basis.values()]

    @property
    def improvements(self) -> list[ScenarioDelta]:
        return self.of_kind("improved")

    @property
    def has_regressions(self) -> bool:
        return bool(self.regressions)

    def summary(self, *, locale: str = "en") -> str:
        """One line with the observed outcomes and the pass rate of both runs."""
        return self._summary(ReportMessages(locale))

    def _summary(self, msg: ReportMessages) -> str:
        by_outcome = Counter(delta.outcome for delta in self.deltas)
        counts = ", ".join(
            msg(_SUMMARY_LABELS[outcome], count=by_outcome[outcome]) for outcome in _OUTCOMES if outcome in by_outcome
        )
        return msg(
            "pass rate {base} -> {head}; {counts}",
            base=_percent(self.base_pass_rate),
            head=_percent(self.head_pass_rate),
            counts=counts or msg("no scenarios"),
        )

    def _gate_lines(self, msg: ReportMessages) -> list[str]:
        if self.head_gate is None:
            return []
        prior = f"{msg.text(self.base_gate.upper())} → " if self.base_gate else ""
        return [
            msg("Suite gate: {status}", status=prior + msg.text(self.head_gate.upper())),
            *(
                msg.text(reason)
                if reason in _POLICY_REASONS or reason in {"Critical case failed", "Critical case unverified"}
                else reason
                for reason in self.head_gate_reasons
            ),
        ]

    def _basis_summary(self, msg: ReportMessages) -> str | None:
        incomplete = sum("unknown" in delta.basis.values() for delta in self.deltas)
        return msg("Unknown provenance for {count} matched case(s).", count=incomplete) if incomplete else None

    def _latency_rows(
        self,
        msg: ReportMessages,
        *,
        encode: Callable[[str], str],
        anonymous: bool = False,
        compact_order: list[ScenarioDelta] | None = None,
    ) -> Iterator[str]:
        order = self.deltas if compact_order is None else compact_order
        for case_index, delta in enumerate(order, 1):
            if delta.base is None or delta.head is None:
                continue
            case = msg("Case {index}", index=case_index) if anonymous else encode(delta._display_name())
            for index, change in enumerate(delta.target_latency, 1):
                target = msg("Target {index}", index=index) if anonymous else encode(change.participant)
                yield msg("{case} / {target}: {comparison}", case=case, target=target, comparison=change.label(msg))
            if delta.shared_target_measurements:
                detail = msg("Shared measurements excluded: {count}", count=delta.shared_target_measurements)
                if not delta.target_latency:
                    detail = msg("unmeasured ({reason})", reason=detail)
                yield msg("{case}: {comparison}", case=case, comparison=detail)
            elif compact_order is None and not delta.target_latency:
                yield msg("{case}: {comparison}", case=case, comparison=msg("unmeasured"))

    def _comment_summary(self, budget: CommentBudget, msg: ReportMessages) -> str:
        heading = "### " + msg("Compared with baseline")
        short = msg(
            "Pass rate: {base} → {head}", base=_percent(self.base_pass_rate), head=_percent(self.head_pass_rate)
        )
        return budget.take(f"\n{heading}\n\n{self._summary(msg)}\n", f"\n{heading}\n\n{short}\n")

    def _comment_details(
        self,
        budget: CommentBudget,
        msg: ReportMessages,
        *,
        include_answers: bool = False,
    ) -> str:
        deltas = [delta for outcome in _OUTCOMES[:-1] for delta in self.deltas if delta.outcome == outcome]
        unchanged = [delta for delta in self.deltas if delta.outcome == "Unchanged"]
        if include_answers:
            deltas.extend(delta for delta in unchanged if delta.head and delta.head.failed_exchange)
            unchanged = [delta for delta in unchanged if not (delta.head and delta.head.failed_exchange)]
        rows = []
        for delta in deltas:
            if delta.scenario_id:
                identifier = " / ".join(_comment_id(value) for value in (delta.scenario_id, delta.source_id) if value)
            else:
                node = delta.test_id.partition("[")[0] if delta.test_id else None
                identifier = " / ".join(_comment_id(value) for value in (node, delta.name) if value)
            attempt = _comment_attempt(delta.attempt_id, delta.artifact_dir, msg)
            basis = delta._basis_note(msg)
            note = f". {basis}." if basis else ""
            case = f"- {msg.text(delta.outcome)}: {identifier} · {delta._result_label(msg)}"
            variants = tuple(f"{case}{reference}{note}" for reference in attempt)
            if include_answers and delta.head and delta.head.failed_exchange:
                lines = exchange_lines(delta.head.failed_exchange, msg, delta)
                fold = (
                    f"\n\n<details><summary>{msg('Review answer')}</summary>\n\n" + "\n".join(lines) + "\n</details>\n"
                )
                variants = (*(row + fold for row in variants), *variants)
            rows.append(variants)
        latency = self._comment_latency(budget, msg, [*deltas, *unchanged], anonymous=False)
        details = budget.take_cases(
            rows,
            total=len(deltas),
            omitted=lambda count: msg("{count} additional cases in the full comparison", count=count),
        )
        summary = self._basis_summary(msg)
        provenance = budget.take(summary + "\n") if summary else ""
        return provenance + details + latency

    def _comment_latency(
        self, budget: CommentBudget, msg: ReportMessages, ordered: list[ScenarioDelta], *, anonymous: bool
    ) -> str:
        measurements = list(self._latency_rows(msg, encode=_comment_id, anonymous=anonymous, compact_order=ordered))
        short_measurements = self._latency_rows(
            msg, encode=lambda value: _comment_id(value, max_chars=24), anonymous=anonymous, compact_order=ordered
        )
        latency = budget.take_cases(
            [
                tuple("- " + msg("Median reply latency: {comparison}", comparison=row) for row in variants)
                for variants in zip(measurements, short_measurements, strict=False)
            ],
            total=len(measurements),
            omitted=lambda count: msg("{count} additional reply latency rows in the full comparison", count=count),
        )
        if not measurements and any(delta.base is not None and delta.head is not None for delta in self.deltas):
            latency = budget.take("\n" + msg("Reply latency was not measured.") + "\n")
        if latency:
            opening = f"\n<details><summary>{msg('Median target reply latency')}</summary>\n"
            closing = "\n</details>\n"
            if budget.take(opening + closing):
                return opening + latency + closing
        return latency

    def to_comment(self, *, locale: str = "en", max_bytes: int | None = None, include_answers: bool = False) -> str:
        """UTF-8 bounded comparison with case identifiers, outcomes and a CI job link."""
        msg = ReportMessages(locale)
        budget = CommentBudget(max_bytes, locale=locale)
        gate_lines = self._gate_lines(msg)
        marker = budget.take(DIFF_MARKER + "\n")
        gate = budget.take(gate_lines[0] + "\n") if gate_lines else ""
        summary = self._comment_summary(budget, msg)
        job = _comment_job(budget, msg)
        details = self._comment_details(budget, msg, include_answers=include_answers) if summary else ""
        reasons = "".join(budget.take(_comment_text(reason) + "\n") for reason in gate_lines[1:])
        return marker + gate + reasons + summary + details + job

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON-ready data."""

        def side(value: ScenarioSide | None) -> dict[str, Any] | None:
            if value is None:
                return None
            return {
                "passed": value.passed,
                "failed": value.failed,
                "warned": value.warned,
                "pass_rate": value.pass_rate,
                "turns": value.turns,
                "total_time": value.total_time,
                "usage": value.usage.to_dict() if value.usage else None,
                "failed_criteria": value.failed_criteria,
                "failure_reason": value.failure_reason,
            }

        return {
            "tolerance": self.tolerance,
            "base": {
                "pass_rate": self.base_pass_rate,
                "total_time": self.base_time,
                "usage": self.base_usage.to_dict() if self.base_usage else None,
                "gate": self.base_gate,
            },
            "head": {
                "pass_rate": self.head_pass_rate,
                "total_time": self.head_time,
                "usage": self.head_usage.to_dict() if self.head_usage else None,
                "gate": self.head_gate,
                "gate_reasons": list(self.head_gate_reasons),
            },
            "counts": {kind: len(self.of_kind(kind)) for kind in _KINDS},
            "scenarios": [
                {
                    "name": delta.name,
                    "test_id": delta.test_id,
                    "kind": delta.kind,
                    "outcome": delta.outcome,
                    "basis": delta.basis,
                    "scenario_id": delta.scenario_id,
                    "source_id": delta.source_id,
                    "attempt_id": delta.attempt_id,
                    "base_gate": delta.base_gate,
                    "head_gate": delta.head_gate,
                    "gate_reason": delta.gate_reason,
                    "base": side(delta.base),
                    "head": side(delta.head),
                    "target_latency": [change.to_dict() for change in delta.target_latency],
                    "shared_target_measurements": delta.shared_target_measurements,
                }
                for delta in self.deltas
            ],
        }

    def to_text(self, *, locale: str = "en") -> str:
        """Quality outcomes and target reply latency for the report diff terminal command."""
        msg = ReportMessages(locale)
        lines = [self._summary(msg)]
        for delta in self.deltas:
            if delta.outcome != "Unchanged":
                basis = delta._basis_note(msg)
                note = f". {basis}." if basis else ""
                lines.append(f"  {msg.text(delta.outcome)}: {delta._display_name()}: {delta._result_label(msg)}{note}")
        if latency := list(self._latency_rows(msg, encode=lambda value: " ".join(value.split()))):
            lines += ["", msg("Median target reply latency"), *(f"  {row}" for row in latency)]
        return "\n".join(lines)

    def to_markdown(self, *, locale: str = "en") -> str:
        """Detailed comparison artifact, including criteria and failure reasons."""
        msg = ReportMessages(locale)
        lines = [
            DIFF_MARKER,
            "## " + msg("Simulations vs baseline"),
            "",
            self._summary(msg),
            *self._gate_lines(msg),
            "",
        ]
        if summary := self._basis_summary(msg):
            lines += [summary, ""]
        for outcome in _OUTCOMES[:-1]:
            deltas = [delta for delta in self.deltas if delta.outcome == outcome]
            if not deltas:
                continue
            lines += [f"### {msg.text(outcome)} ({len(deltas)})", ""]
            for delta in deltas:
                lines.append(f"- **{_md(delta._display_name())}**: {delta._result_label(msg)}")
                if basis := delta._basis_note(msg):
                    lines.append(f"  - {basis}.")
                head = delta.head
                if head is not None and delta.kind in ("regressed", "new", "unverified"):
                    lines += [
                        "  - " + msg("failed criterion: {criterion}", criterion=_md(criterion))
                        for criterion in head.failed_criteria
                    ]
                    if head.failure_reason:
                        lines.append(f"  - {_md(head.failure_reason[:300])}")
            lines.append("")
        quiet = sum(delta.outcome == "Unchanged" for delta in self.deltas)
        lines += [
            f"| | {msg('Baseline')} | {msg('This run')} | {msg('Change')} |",
            "|---|--:|--:|--:|",
            (
                f"| {msg('Pass rate')} | {_percent(self.base_pass_rate)} | {_percent(self.head_pass_rate)} | "
                f"{_rate_change(self.base_pass_rate, self.head_pass_rate, msg)} |"
            ),
            (
                f"| {msg('Time')} | {msg('{seconds:.1f}s', seconds=self.base_time)} "
                f"| {msg('{seconds:.1f}s', seconds=self.head_time)} "
                f"| {msg.number(self.head_time - self.base_time, '+,.1f')}{msg('s')} |"
            ),
        ]
        if self.base_usage or self.head_usage:
            before = self.base_usage.total_tokens if self.base_usage else 0
            after = self.head_usage.total_tokens if self.head_usage else 0
            lines.append(
                f"| {msg('Agent tokens')} | {msg.number(before, ',')} | {msg.number(after, ',')} | "
                f"{msg.number(after - before, '+,.0f')} |"
            )
        lines += ["", msg("{count} scenario(s) unchanged.", count=quiet), ""]
        lines.extend(self.latency_markdown(msg))
        return "\n".join(lines)

    def latency_markdown(self, msg: ReportMessages, *, anonymous: bool = False) -> list[str]:
        rows = list(self._latency_rows(msg, encode=_comment_text, anonymous=anonymous))
        if not rows:
            return []
        return ["### " + msg("Median target reply latency"), "", *(f"- {row}" for row in rows), ""]


def _md(text: str) -> str:
    return text.replace("\n", " ").replace("|", "\\|")


def _rate_change(before: float | None, after: float | None, msg: ReportMessages) -> str:
    if before is None or after is None:
        return "-"
    return msg.number((after - before) * 100, "+,.0f") + msg(" pt")


def diff_reports(base: Mapping[str, Any], head: Mapping[str, Any], *, tolerance: float = 0.0) -> ReportDiff:
    """Compare two reports (the parsed ``--sim-report`` JSON): ``base`` is the run to measure against.

    ``tolerance`` is how far a scenario's pass rate (0 to 1) may move before it
    counts as regressed or improved. With single runs any flip counts; with
    trials, ``tolerance=0.2`` lets one trial out of five go the other way.
    """
    if not 0.0 <= tolerance < 1.0:
        raise ValueError(f"tolerance must be at least 0 and below 1, got {tolerance}")
    base_cases, head_cases = _cases(base), _cases(head)
    deltas = []
    for key in dict.fromkeys([*head_cases, *base_cases]):
        base_case, head_case = base_cases.get(key), head_cases.get(key)
        case = head_cases[key] if head_case is not None else base_cases[key]
        base_side, head_side = base_case.side if base_case else None, head_case.side if head_case else None
        latency, shared_measurements = _target_latency(base_case, head_case)
        deltas.append(
            ScenarioDelta(
                name=case.name,
                test_id=case.test_id,
                kind=_kind(base_side, head_side, tolerance),
                base=base_side,
                head=head_side,
                basis=_basis(base_case, head_case),
                scenario_id=_string(case.source.get("scenario_id")),
                source_id=_string(case.source.get("scenario")),
                attempt_id=case.attempt_id,
                base_gate=base_case.gate_status if base_case else None,
                head_gate=head_case.gate_status if head_case else None,
                gate_reason=head_case.gate_reason if head_case else None,
                artifact_dir=head_case.artifact_dir if head_case else None,
                target_latency=latency,
                shared_target_measurements=shared_measurements,
            )
        )
    base_gate, head_gate = _gate(base), _gate(head)
    reasons = [
        reason for reason in head_gate.get("reasons") or () if isinstance(reason, str) and reason in _POLICY_REASONS
    ]
    critical = {_status(row.get("status")) for row in _objects(head_gate.get("cases")) if row.get("critical") is True}
    if "fail" in critical:
        reasons.append("Critical case failed")
    if "unverified" in critical:
        reasons.append("Critical case unverified")
    return ReportDiff(
        deltas=deltas,
        base_pass_rate=_rate(base_cases),
        head_pass_rate=_rate(head_cases),
        base_time=sum(case.side.total_time for case in base_cases.values()),
        head_time=sum(case.side.total_time for case in head_cases.values()),
        base_usage=_total_usage(base_cases),
        head_usage=_total_usage(head_cases),
        tolerance=tolerance,
        base_gate=_status(base_gate.get("status")),
        head_gate=_status(head_gate.get("status")),
        head_gate_reasons=tuple(reasons),
    )


def load_report(path: Path) -> dict[str, Any]:
    """Read a ``--sim-report`` JSON file; anything else raises ``ValueError`` naming the file."""
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read the report {path}: {exc}") from exc
    if not isinstance(report, dict) or not isinstance(report.get("scenarios"), list):
        raise ValueError(f"{path} is not a simulhausen JSON report (no 'scenarios' list)")  # noqa: TRY004 - bad file content, not a bad argument type
    return report
