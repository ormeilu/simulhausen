from typing import Any

import pytest
from pydantic import ValidationError

from simulhausen.policy import GatePolicy, evaluate
from simulhausen.reporting import ScenarioRecord
from simulhausen.types import ScenarioResult


def _attempt(name: str, outcome: str, *, scheduled: int | None = None) -> ScenarioRecord:
    return ScenarioRecord(
        ScenarioResult(name, "", outcome == "pass", harness_error=outcome == "warn", trials=scheduled),
        test_id=f"tests.py::test_{name}",
    )


def test_suite_votes_once_per_case_and_includes_threshold_equality() -> None:
    records = [_attempt("easy", "pass")] * 99 + [_attempt("hard", "fail")]
    warning = evaluate(GatePolicy(fail_below=0.5, warn_below=0.51), records)
    assert (warning.status, warning.ordinary_passed, warning.ordinary_verified) == ("warn", 1, 2)
    assert evaluate(GatePolicy(fail_below=0.5, warn_below=0.5), records).status == "pass"
    assert evaluate(GatePolicy(fail_below=0.51), records).status == "fail"


def test_per_case_threshold_and_attempt_sufficiency_are_independent() -> None:
    config = GatePolicy.model_validate(
        {
            "min_verification": 0.5,
            "scenario": [
                {"test_id": "tests.py::test_flaky", "name": "flaky", "trial_pass_rate": 0.5, "min_judged_fraction": 0.5}
            ],
        }
    )
    records = [
        _attempt("flaky", "pass"),
        _attempt("flaky", "fail"),
        _attempt("flaky", "warn"),
        _attempt("flaky", "warn"),
        _attempt("partial", "pass", scheduled=3),
    ]
    decision = evaluate(config, records)
    assert (decision.status, decision.ordinary_passed, decision.ordinary_verified, decision.verified) == (
        "pass",
        1,
        1,
        1,
    )
    flaky, partial = decision.cases
    assert (flaky.passed, flaky.failed, flaky.warned, flaky.verified, flaky.status) == (1, 1, 2, True, "pass")
    assert (partial.verified, partial.missing, partial.status) == (False, 2, "unverified")


def test_critical_failure_and_missing_required_cases_block_even_with_lenient_coverage() -> None:
    config = GatePolicy.model_validate(
        {
            "min_verification": 0,
            "fail_below": 0,
            "scenario": [
                {"test_id": "tests.py::test_critical", "name": "critical", "critical": True},
                {"test_id": "tests.py::test_old", "name": "old", "critical": True},
            ],
        }
    )
    records = [_attempt("critical", "fail"), _attempt("critical", "pass"), _attempt("critical", "warn")]
    decision = evaluate(config, records, ["tests.py::test_old", "tests.py::test_skipped"])
    critical, old, skipped = decision.cases
    assert (critical.status, critical.verified, old.status, skipped.name) == ("fail", False, "unverified", None)
    assert decision.status == "fail" and decision.total == 3
    assert "Critical scenario tests.py::test_critical / critical: product failure" in decision.reasons
    assert "Critical scenario tests.py::test_old / old: unverified" in decision.reasons


def test_a_wholly_unverified_or_empty_gate_fails_even_when_coverage_minimum_is_zero() -> None:
    policy = GatePolicy(min_verification=0, min_judged_fraction=0)
    for records in ([], [_attempt("offline", "warn")]):
        decision = evaluate(policy, records)
        assert decision.status == "fail"
        assert decision.reasons == ["No scenarios verified"]


@pytest.mark.parametrize(
    "values",
    [
        {"fail_below": True},
        {"warn_below": "0.9"},
        {"warn_below": float("nan")},
        {"min_verification": 1.01},
        {"fail_below": 1, "warn_below": 0},
        {"scenario": [{"test_id": "tests.py::test_a"}]},
        {"scenario": [{"test_id": "a", "name": "b"}] * 2},
        {"fail_blw": 0},
        {"scenario": [{"test_id": "", "name": ""}]},
    ],
)
def test_invalid_policy_is_rejected(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GatePolicy.model_validate(values)


def test_repeated_partial_batches_keep_missing_scheduled_trials_visible() -> None:
    first = _attempt("case", "pass", scheduled=3)
    second = _attempt("case", "pass", scheduled=3)
    first.result.trial = second.result.trial = 1
    decision = evaluate(GatePolicy(), [first, second, _attempt("case", "pass")])
    [case] = decision.cases
    assert (case.missing, case.verified, case.passed) == (4, False, 3)
    assert decision.status == "fail"
