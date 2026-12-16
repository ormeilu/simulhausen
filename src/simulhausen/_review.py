"""One review entry per gate case, including missing and mixed outcomes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from simulhausen.types import ScenarioStatus

if TYPE_CHECKING:
    from simulhausen.policy import CaseDecision, GateDecision
    from simulhausen.reporting import ScenarioRecord
    from simulhausen.types import ScenarioResult


@dataclass
class ReviewCase:
    test_id: str | None
    name: str | None
    decision: CaseDecision | None = None
    attempts: list[ScenarioResult] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(result.status is ScenarioStatus.PASS for result in self.attempts)

    @property
    def failed(self) -> int:
        return sum(result.status is ScenarioStatus.FAIL for result in self.attempts)

    @property
    def warned(self) -> int:
        return sum(result.status is ScenarioStatus.WARN for result in self.attempts)

    @property
    def example(self) -> ScenarioResult | None:
        """Prefer the earliest failing trial even if concurrent trials finished out of order."""
        priority = {ScenarioStatus.FAIL: 0, ScenarioStatus.WARN: 1, ScenarioStatus.PASS: 2}
        if not self.attempts:
            return None
        return min(self.attempts, key=lambda a: (priority[a.status], a.trial or 1))

    def priority(self) -> int:
        if self.decision and self.decision.critical and self.decision.status != "pass":
            return 0
        if self.failed or (self.decision and self.decision.status == "fail"):
            return 1
        if self.warned or (self.decision and self.decision.status == "unverified"):
            return 2
        return 3

    @property
    def needs_review(self) -> bool:
        return self.priority() < 3


def review_cases(records: list[ScenarioRecord], gate: GateDecision | None) -> list[ReviewCase]:
    cases = {(c.test_id, c.name): ReviewCase(c.test_id, c.name, c) for c in gate.cases} if gate else {}
    for record in records:
        key = record.test_id, record.result.name
        if key not in cases:
            cases[key] = ReviewCase(*key)
        cases[key].attempts.append(record.result)
    return sorted(cases.values(), key=ReviewCase.priority)
