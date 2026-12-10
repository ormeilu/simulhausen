"""Release policy for a pytest suite of scenario attempts."""

from __future__ import annotations

import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from simulhausen.types import ScenarioStatus

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from simulhausen.reporting import ScenarioRecord
    from simulhausen.types import ScenarioResult

type Rate = Annotated[float, Field(ge=0, le=1)]
type Identifier = Annotated[str, Field(min_length=1)]
type CaseKey = tuple[str | None, str | None]


class CaseRule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    test_id: Identifier
    name: Identifier
    critical: bool = False
    trial_pass_rate: Rate | None = None
    min_judged_fraction: Rate | None = None


class GatePolicy(BaseModel):
    """Thresholds are inclusive minima. Each inventory entry is expected even when deselected."""

    model_config = ConfigDict(extra="forbid", strict=True)
    trial_pass_rate: Rate = 1.0
    min_judged_fraction: Rate = 1.0
    fail_below: Rate = 1.0
    warn_below: Rate = 1.0
    min_verification: Rate = 1.0
    scenario: list[CaseRule] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_rules(self) -> Self:
        if self.fail_below > self.warn_below:
            raise ValueError("fail_below must be <= warn_below")
        keys = {(rule.test_id, rule.name) for rule in self.scenario}
        if len(keys) != len(self.scenario):
            raise ValueError("duplicate (test_id, name) in scenario inventory")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        with path.open("rb") as stream:
            return cls.model_validate(tomllib.load(stream))


@dataclass(frozen=True)
class CaseDecision:
    test_id: str | None
    name: str | None
    critical: bool
    trial_pass_rate: float
    min_judged_fraction: float
    passed: int
    failed: int
    warned: int
    missing: int
    verified: bool
    status: Literal["pass", "fail", "unverified"]
    reason: str


@dataclass(frozen=True)
class GateDecision:
    status: Literal["pass", "warn", "fail"]
    reasons: list[str]
    trial_pass_rate: float
    min_judged_fraction: float
    fail_below: float
    warn_below: float
    min_verification: float
    ordinary_passed: int
    ordinary_verified: int
    verified: int
    total: int
    cases: list[CaseDecision]
    pytest_exit_code_before_gate: int | None = None


def _expected_attempts(attempts: list[ScenarioResult]) -> int:
    """Lower bound on scheduled attempts, including trials that stopped before recording a result."""
    batches: defaultdict[int, list[int | None]] = defaultdict(list)
    singles = 0
    for attempt in attempts:
        if attempt.trials is None:
            singles += 1
        else:
            batches[attempt.trials].append(attempt.trial)
    expected = singles
    for size, trials in batches.items():
        # A repeated ordinal proves another batch started, even if neither batch finished.
        counts = Counter(index for index in trials if index is not None)
        expected += max(len(trials), size * max(counts.values(), default=1))
    return expected


def _decide_case(
    key: CaseKey, attempts: list[ScenarioResult], policy: GatePolicy, rule: CaseRule | None, scheduled: int | None
) -> CaseDecision:
    critical = bool(rule and rule.critical)
    pass_rate = rule.trial_pass_rate if rule and rule.trial_pass_rate is not None else policy.trial_pass_rate
    min_judged = (
        rule.min_judged_fraction if rule and rule.min_judged_fraction is not None else policy.min_judged_fraction
    )
    passed = sum(attempt.status is ScenarioStatus.PASS for attempt in attempts)
    failed = sum(attempt.status is ScenarioStatus.FAIL for attempt in attempts)
    judged = passed + failed
    expected = _expected_attempts(attempts)
    missing = expected - len(attempts)
    complete = True
    if scheduled is not None:
        slots = {attempt.trial or 1 for attempt in attempts}
        missing = len(set(range(1, scheduled + 1)) - slots)
        complete = not missing and len(attempts) == scheduled
        expected = max(expected, scheduled)
    verified = complete and judged > 0 and judged / expected >= min_judged
    status: Literal["pass", "fail", "unverified"]
    if critical and failed:
        status, reason = "fail", "Critical product failure"
    elif not verified:
        status = "unverified"
        reason = "Insufficient judged attempts" if attempts else "No attempts recorded"
        if not complete:
            reason = "Pinned attempt inventory incomplete or repeated"
    elif passed / judged >= pass_rate:
        status, reason = "pass", "Trial pass threshold met"
    else:
        status, reason = "fail", "Below trial pass threshold"
    return CaseDecision(
        test_id=key[0],
        name=key[1],
        critical=critical,
        trial_pass_rate=pass_rate,
        min_judged_fraction=min_judged,
        passed=passed,
        failed=failed,
        warned=len(attempts) - judged,
        missing=missing,
        verified=verified,
        status=status,
        reason=reason,
    )


def evaluate(
    policy: GatePolicy,
    records: Iterable[ScenarioRecord],
    selected: Iterable[str] = (),
    *,
    scheduled: Mapping[CaseKey, int] | None = None,
) -> GateDecision:
    """Give each (pytest node ID, scenario name) one vote, regardless of its trial count."""
    rules = {(rule.test_id, rule.name): rule for rule in policy.scenario}
    grouped: defaultdict[CaseKey, list[ScenarioResult]] = defaultdict(list)
    for record in records:
        grouped[record.test_id, record.result.name].append(record.result)
    keys: set[CaseKey] = set(grouped) | set(rules)
    known_tests = {test_id for test_id, _ in keys}
    keys.update((test_id, None) for test_id in selected if test_id not in known_tests)
    cases = [
        _decide_case(key, grouped[key], policy, rules.get(key), scheduled.get(key) if scheduled else None)
        for key in sorted(keys, key=lambda key: (key[0] or "", key[1] or ""))
    ]
    ordinary = [case for case in cases if case.verified and not case.critical]
    passed = sum(case.status == "pass" for case in ordinary)
    verified = sum(case.verified for case in cases)
    reasons: list[str] = []
    if scheduled and any(
        case.missing or case.passed + case.failed + case.warned != scheduled[(case.test_id, case.name)]
        for case in cases
    ):
        reasons.append("Incomplete pinned verification: the scheduled attempts were not executed exactly once")
    for case in cases:
        if case.critical and case.status != "pass":
            reason = "product failure" if case.status == "fail" else "unverified"
            reasons.append(f"Critical scenario {case.test_id} / {case.name}: {reason}")
    if not verified:
        reasons.append("No scenarios verified")
    elif verified / len(cases) < policy.min_verification:
        reasons.append("Verification coverage below min_verification")
    if ordinary and passed / len(ordinary) < policy.fail_below:
        reasons.append("Ordinary pass rate below fail_below")
    status: Literal["pass", "warn", "fail"] = "fail" if reasons else "pass"
    if not reasons and ordinary and passed / len(ordinary) < policy.warn_below:
        reasons.append("Ordinary pass rate below warn_below")
        status = "warn"
    if not reasons:
        reasons.append("All gate thresholds met")
    return GateDecision(
        status=status,
        reasons=reasons,
        trial_pass_rate=policy.trial_pass_rate,
        min_judged_fraction=policy.min_judged_fraction,
        fail_below=policy.fail_below,
        warn_below=policy.warn_below,
        min_verification=policy.min_verification,
        ordinary_passed=passed,
        ordinary_verified=len(ordinary),
        verified=verified,
        total=len(cases),
        cases=cases,
    )
