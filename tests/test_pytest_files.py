import json
import shutil
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def refund(pytester: pytest.Pytester) -> pytest.Pytester:
    pytester.makeini("[pytest]\npythonpath = .")
    for name in ("refund_agent.py", "refund-once.toml", "refund-gate.toml"):
        shutil.copyfile(EXAMPLES / name, pytester.path / name)
    return pytester


@pytest.mark.parametrize(("locale", "outcome"), [("en", "Outcome"), ("ru", "Результат")])
def test_qa_file_runs_independent_trials_with_trace_and_evidence(
    refund: pytest.Pytester, locale: str, outcome: str
) -> None:
    run = refund.runpytest_subprocess(
        "refund-once.toml::refund-once",
        "--sim-trials=2",
        "--sim-gate=refund-gate.toml",
        "--sim-report=out.json",
        "--sim-artifacts=artifacts",
        f"--sim-locale={locale}",
    )
    run.assert_outcomes(passed=1)
    assert run.ret == 0
    report = json.loads((refund.path / "out.json").read_text())
    assert [attempt["trial"] for attempt in report["scenarios"]] == [1, 2]
    assert len({attempt["attempt_id"] for attempt in report["scenarios"]}) == 2
    for attempt in report["scenarios"]:
        folder = refund.path / attempt["artifact_dir"]
        result = json.loads((folder / "simulhausen-result.json").read_text())
        assert result["attempt_id"] == attempt["attempt_id"]
        assert result["snapshots"][0]["value"] == []
        assert all(check["passed"] for check in result["checks"])
        assert f"## {outcome}: PASS" in (folder / "transcript.md").read_text(encoding="utf-8")
        (stream,) = (folder / "events").glob("*.jsonl")
        events = [json.loads(line) for line in stream.read_text().splitlines()]
        assert {event["attempt_id"] for event in events} == {attempt["attempt_id"]}
        assert any(e["kind"] == "tool" and e["name"] == "issue_refund" for e in events)


def test_faulty_target_and_discovery(refund: pytest.Pytester) -> None:
    source = (refund.path / "refund-once.toml").read_text()
    (refund.path / "ledger.scenario.toml").write_text(
        source.replace("scripted = true", "scripted = true, allow_duplicate = true")
    )
    run = refund.runpytest_subprocess("-m", "simulation")
    run.assert_outcomes(failed=1)
    assert run.ret == pytest.ExitCode.TESTS_FAILED
    assert "after-repeat" in run.stdout.str()


def test_invalid_declaration_is_collection_error(pytester: pytest.Pytester) -> None:
    doc = {"name": "orphan", "description": "missing target", "checks": [{"type": "tool_called", "tool": "refund"}]}
    (pytester.path / "case.json").write_text(json.dumps(doc))
    run = pytester.runpytest_subprocess("case.json")
    assert run.ret == pytest.ExitCode.INTERRUPTED
    assert "declare the target" in run.stdout.str()


def test_skipped_declarative_item_is_unverified(refund: pytest.Pytester) -> None:
    refund.makeconftest(
        "import pytest\n"
        "def pytest_collection_modifyitems(items):\n"
        "    for item in items: item.add_marker(pytest.mark.skip(reason='offline'))\n"
    )
    run = refund.runpytest_subprocess("refund-once.toml", "--sim-gate=refund-gate.toml", "--sim-report=out.json")
    run.assert_outcomes(skipped=1)
    assert run.ret == pytest.ExitCode.TESTS_FAILED
    gate = json.loads((refund.path / "out.json").read_text())["gate"]
    assert gate["status"] == "fail" and gate["verified"] == 0


def test_baseline_note_survives_a_failed_pytest_gate(refund: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI_JOB_URL", "https://gitlab.example/jobs/42")
    flags = ["refund-once.toml", "--sim-gate=refund-gate.toml"]
    base = refund.runpytest_subprocess(*flags, "--sim-report=baseline.json")
    assert base.ret == pytest.ExitCode.OK

    declaration = refund.path / "refund-once.toml"
    original = declaration.read_text()
    declaration.write_text(original.replace("scripted = true", "scripted = true, allow_duplicate = true"))
    head = refund.runpytest_subprocess(
        *flags, "--sim-report=head.json", "--sim-report-comment=comment.md", "--sim-report-baseline=baseline.json"
    )
    assert head.ret == pytest.ExitCode.TESTS_FAILED
    head.assert_outcomes(passed=1)
    report = json.loads((refund.path / "head.json").read_text())
    first = json.loads((refund.path / "baseline.json").read_text())["scenarios"][0]
    attempt = report["scenarios"][0]
    assert first["provenance"] == attempt["provenance"]

    text = (refund.path / "comment.md").read_text()
    assert "Suite gate: FAIL" in text
    assert "1 newly failing" in text
    assert "PASS → FAIL" in text
    assert f"<code>{attempt['attempt_id']}</code>" in text
    assert "[Open CI job](<https://gitlab.example/jobs/42>)" in text
    assert "Order 1042 has a duplicate refund." in text
    assert (
        text.index("Order 1042 has a duplicate refund.") < text.index("<details>") < text.index(attempt["attempt_id"])
    )
    assert "cents=4900" not in text
    assert "observed" not in text


def test_missing_baseline_reports_pytest_usage_error(refund: pytest.Pytester) -> None:
    run = refund.runpytest_subprocess(
        "refund-once.toml", "--sim-report-comment=comment.md", "--sim-report-baseline=missing.json"
    )
    assert run.ret == pytest.ExitCode.USAGE_ERROR
    assert "--sim-report-baseline: cannot read the report" in run.stderr.str()
