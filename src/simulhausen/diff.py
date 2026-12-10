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
from dataclasses import dataclass, field
from fractions import Fraction
from typing import TYPE_CHECKING, Any, Literal

from simulhausen.reporting import _ci_job_url, _comment_attempt, _comment_id
from simulhausen.types import Usage

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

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
_OUTCOMES = (
    "Newly failing",
    "Fixed",
    "Pass rate fell",
    "Pass rate rose",
    "Gate decision changed",
    "New",
    "Removed",
    "Unverified",
    "Verified",
    "Basis changed",
    "Unchanged",
)
_SUMMARY_LABELS = {
    "Pass rate fell": "with a lower pass rate",
    "Pass rate rose": "with a higher pass rate",
    "Gate decision changed": "with a gate change",
    "Basis changed": "with a changed basis",
}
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
        runs = self.judged + self.warned
        if runs == 1:
            return "PASS" if self.passed else "FAIL" if self.failed else "WARN"
        text = f"{self.passed}/{self.judged} passed" if self.judged else "not verified"
        return f"{text} (+{self.warned} WARN)" if self.warned and self.judged else text

    def add(self, scenario: Mapping[str, Any]) -> None:
        status = _attempt_status(scenario)
        if status == "pass":
            self.passed += 1
        elif status == "warn":
            self.warned += 1
        else:
            self.failed += 1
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

    @property
    def change(self) -> str:
        """``PASS → FAIL``, ``4/5 passed → 2/5 passed``, ``new: FAIL``."""
        if self.base is None:
            return f"new: {self.head.label}" if self.head else "new"
        if self.head is None:
            return f"removed (was {self.base.label})"
        return f"{self.base.label} → {self.head.label}"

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
        parts = []
        for status in ("changed", "unknown"):
            fields = ", ".join(key for key, value in self.basis.items() if value == status)
            if fields:
                parts.append(f"{'Changed' if status == 'changed' else 'Unknown provenance'}: {fields}")
        return ". ".join(parts)

    def _display_name(self) -> str:
        return f"{self.name} ({self.source_id})" if self.source_id else self.name

    def _result_label(self) -> str:
        if self.head_gate is None:
            return self.change
        before = f"{self.base_gate.upper()} → " if self.base_gate else ""
        reason = f", {self.gate_reason}" if self.gate_reason else ""
        return f"{self.change} (gate {before}{self.head_gate.upper()}{reason})"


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

    def add(self, attempt: Mapping[str, Any]) -> None:
        self.side.add(attempt)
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


def _signed(value: float, unit: str = "", digits: int = 0) -> str:
    return f"{value:+,.{digits}f}{unit}"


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

    def summary(self) -> str:
        """One line with the observed outcomes and the pass rate of both runs."""
        by_outcome = Counter(delta.outcome for delta in self.deltas)
        counts = ", ".join(
            f"{by_outcome[outcome]} {_SUMMARY_LABELS.get(outcome, outcome.lower())}"
            for outcome in _OUTCOMES
            if outcome in by_outcome
        )
        return (
            f"pass rate {_percent(self.base_pass_rate)} -> {_percent(self.head_pass_rate)}; {counts or 'no scenarios'}"
        )

    def _gate_lines(self) -> list[str]:
        if self.head_gate is None:
            return []
        prior = f"{self.base_gate.upper()} → " if self.base_gate else ""
        return [f"Suite gate: {prior}{self.head_gate.upper()}", *self.head_gate_reasons]

    def _basis_summary(self) -> str | None:
        incomplete = sum("unknown" in delta.basis.values() for delta in self.deltas)
        return f"Unknown provenance for {incomplete} matched case(s)." if incomplete else None

    def _comment_lines(self, *, anonymous: bool = False, artifact_dirs: frozenset[str] = frozenset()) -> list[str]:
        lines = ["### Compared with baseline", "", self.summary()]
        if summary := self._basis_summary():
            lines.append(summary)
        deltas = [delta for outcome in _OUTCOMES[:-1] for delta in self.deltas if delta.outcome == outcome]
        if deltas:
            lines.append("")
        for index, delta in enumerate(deltas[:5], 1):
            if anonymous:
                identifier = f"Case {index}"
            elif delta.scenario_id:
                identifier = " / ".join(_comment_id(value) for value in (delta.scenario_id, delta.source_id) if value)
            else:
                node = delta.test_id.partition("[")[0] if delta.test_id else None
                identifier = " / ".join(_comment_id(value) for value in (node, delta.name) if value)
            attempt = _comment_attempt(
                delta.attempt_id,
                delta.artifact_dir if not anonymous or delta.artifact_dir in artifact_dirs else None,
                opaque_only=anonymous,
            )
            note = f". {delta.basis_note}." if delta.basis_note else ""
            lines.append(f"- {delta.outcome}: {identifier} · {delta._result_label()}{attempt}{note}")
        if len(deltas) > 5:
            lines.append(f"- {len(deltas) - 5} additional cases in the full comparison")
        return lines

    def to_comment(self) -> str:
        """Bounded comparison note with case identifiers, outcomes and a CI job link."""
        gate_lines = self._gate_lines()
        lines = [DIFF_MARKER, *gate_lines, ""]
        lines.extend(self._comment_lines())
        if url := _ci_job_url():
            lines += ["", f"CI job: {url}"]
        return "\n".join(lines) + "\n"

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
                }
                for delta in self.deltas
            ],
        }

    def to_markdown(self) -> str:
        """Detailed comparison artifact, including criteria and failure reasons."""
        lines = [DIFF_MARKER, "## Simulations vs baseline", "", self.summary(), *self._gate_lines(), ""]
        if summary := self._basis_summary():
            lines += [summary, ""]
        for outcome in _OUTCOMES[:-1]:
            deltas = [delta for delta in self.deltas if delta.outcome == outcome]
            if not deltas:
                continue
            lines += [f"### {outcome} ({len(deltas)})", ""]
            for delta in deltas:
                lines.append(f"- **{_md(delta._display_name())}**: {delta._result_label()}")
                if delta.basis_note:
                    lines.append(f"  - {delta.basis_note}.")
                head = delta.head
                if head is not None and delta.kind in ("regressed", "new", "unverified"):
                    lines += [f"  - failed criterion: {_md(criterion)}" for criterion in head.failed_criteria]
                    if head.failure_reason:
                        lines.append(f"  - {_md(head.failure_reason[:300])}")
            lines.append("")
        quiet = sum(delta.outcome == "Unchanged" for delta in self.deltas)
        lines += [
            "| | Baseline | This run | Change |",
            "|---|--:|--:|--:|",
            (
                f"| Pass rate | {_percent(self.base_pass_rate)} | {_percent(self.head_pass_rate)} | "
                f"{_rate_change(self.base_pass_rate, self.head_pass_rate)} |"
            ),
            (
                f"| Time | {self.base_time:.1f}s | {self.head_time:.1f}s | "
                f"{_signed(self.head_time - self.base_time, 's', 1)} |"
            ),
        ]
        if self.base_usage or self.head_usage:
            before = self.base_usage.total_tokens if self.base_usage else 0
            after = self.head_usage.total_tokens if self.head_usage else 0
            lines.append(f"| Agent tokens | {before:,} | {after:,} | {_signed(after - before)} |")
        lines += ["", f"{quiet} scenario(s) unchanged.", ""]
        return "\n".join(lines)


def _md(text: str) -> str:
    return text.replace("\n", " ").replace("|", "\\|")


def _rate_change(before: float | None, after: float | None) -> str:
    if before is None or after is None:
        return "-"
    return _signed((after - before) * 100, " pt")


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
