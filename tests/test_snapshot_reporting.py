import json
import shutil
import sys
from pathlib import Path

import pytest
from pydantic import JsonValue

from simulhausen._report_locale import ReportMessages
from simulhausen._snapshot_report import snapshot_details, snapshot_diagnosis
from simulhausen.types import SnapshotReport, _SnapshotCheck

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_refund_snapshot_appears_once_in_detailed_reports_and_cli(pytester: pytest.Pytester) -> None:
    pytester.makeini("[pytest]\npythonpath = .")
    spec = (
        (EXAMPLES / "refund-once.toml")
        .read_text()
        .replace("scripted = true }", "scripted = true, allow_duplicate = true }")
    )
    header, *checks = spec.split("[[scenarios.checks]]")
    scenario = pytester.path / "refund.toml"
    scenario.write_text("[[scenarios.checks]]".join([header, *reversed(checks)]))
    shutil.copyfile(EXAMPLES / "refund_agent.py", pytester.path / "refund_agent.py")

    run = pytester.runpytest_subprocess(
        "refund.toml",
        "--sim-benchmark",
        "--sim-locale=ru",
        "--sim-artifacts=attempts",
        "--sim-report=report.json",
        "--sim-report-md=report.md",
        "--sim-report-comment=comment.md",
    )
    assert run.ret == pytest.ExitCode.OK
    (artifact,) = (pytester.path / "attempts").rglob("transcript.md")
    for path in (artifact, pytester.path / "report.md"):
        markdown = path.read_text()
        if path == artifact:
            summary, fold, details = markdown.partition("<details><summary>Подробности проверки снимков</summary>")
        else:
            summary, fold, details = markdown.partition("<details>")
            assert "Ожидалось записей: 1 · Получено: 2" in summary
            assert "| Ошибки скрипта или выполнения | 0 |" in markdown
            assert "Ошибка скрипта или выполнения" not in markdown
            assert "Ход сценария" not in details
            assert json.loads((pytester.path / "report.json").read_text())["scenarios"][0]["attempt_id"] in details
        assert fold
        assert "Ход сценария" in summary
        assert (
            summary.index("До первого запроса — Возвратов нет.")
            < summary.index("После первого запроса — Один возврат.")
            < summary.index("После повторного запроса — Зарегистрированы два возврата. Должен был остаться один.")
        )
        assert "(снимок `after-repeat`)" not in summary
        assert "Лишняя запись (повтор)" not in summary
        assert "Обе выборки пусты." in markdown  # noqa: RUF001
        assert "Совпало записей: 1" in markdown
        assert "The repeated request leaves exactly one refund (снимок `after-repeat`)" in details
        assert "Ожидалось записей: 1 · Получено: 2" in markdown
        assert 'Лишняя запись (повтор) в `$[1]`: `cents=4900, order="1042"`.' in markdown
        assert markdown.count("cents=4900") == 1
        assert "(observed [" not in markdown
    assert "cents=4900" not in (pytester.path / "comment.md").read_text()

    result = json.loads(artifact.with_name("simulhausen-result.json").read_text())
    report = json.loads((pytester.path / "report.json").read_text())
    [record] = report["scenarios"]
    assert result["snapshots"][-1]["value"] == [{"order": "1042", "cents": 4900}] * 2
    assert result["status"] == record["status"] == "fail"
    assert result["reward"] == {"reward": 0}
    assert record["verdicts"] == result["record"]["verdicts"]
    assert "_snapshot_report" not in result["record"] and "_snapshot_report" not in record

    cli = pytester.run(
        sys.executable,
        "-m",
        "simulhausen",
        "harbor",
        "judge",
        "--scenario",
        str(scenario),
        "--transcript",
        str(artifact.with_name("transcript.json")),
        "--out",
        "regraded",
    )
    assert cli.ret == 0
    original_calls = result["record"]["target_calls"]
    assert len(original_calls) == 2 and all(call["outcome"] == "reply" for call in original_calls)
    replayed = json.loads((pytester.path / "regraded" / "simulhausen-result.json").read_text())["record"]
    assert replayed["target_calls"] == original_calls and replayed["target_calls_replayed"] is True
    assert replayed["target_measurement_id"] == result["record"]["target_measurement_id"]
    trial = pytester.run(
        sys.executable,
        "-m",
        "simulhausen",
        "harbor",
        "judge",
        "--trial-recording",
        "--scenario",
        str(scenario),
        "--transcript",
        str(artifact.with_name("transcript.json")),
        "--out",
        "trial",
    )
    assert trial.ret == 0
    current = json.loads((pytester.path / "trial" / "simulhausen-result.json").read_text())["record"]
    assert current["target_calls"] == original_calls and "target_calls_replayed" not in current
    printed = cli.stdout.str()
    assert "The repeated request leaves exactly one refund (snapshot after-repeat)" in printed
    assert "Expected items: 1 · Observed: 2" in printed
    assert 'Extra duplicate item at $[1]: cents=4900, order="1042".' in printed
    assert printed.count("cents=4900") == 1
    regraded = (pytester.path / "regraded" / "transcript.md").read_text()
    assert "Before the first request — No refunds." in regraded
    assert "After the first request — One refund." in regraded
    assert "After the repeated request — Two refunds were recorded; only one was expected." in regraded

    policy = pytester.path / "policy.toml"
    policy.write_text('[evidence_export]\nomit_fields = ["cents"]\n')
    filtered = pytester.runpytest_subprocess(
        "refund.toml",
        "--sim-benchmark",
        f"--sim-export-policy={policy}",
        "--sim-artifacts=filtered",
        "--sim-report-md=filtered.md",
    )
    assert filtered.ret == pytest.ExitCode.OK
    (filtered_transcript,) = (pytester.path / "filtered").rglob("transcript.md")
    for path in (filtered_transcript, pytester.path / "filtered.md"):
        markdown = path.read_text()
        assert "What happened" not in markdown
        assert "Order 1042 has a duplicate refund." not in markdown
        assert "Some snapshot evidence was omitted." in markdown


@pytest.mark.parametrize(
    ("expected", "observed", "detail"),
    [
        (["one", "two"], ["two", "one"], 'Item order differs at $[0]. Expected "one", observed "two".'),
        (["one", "two"], ["two", "one", "one"], "Shared items are in a different order at $."),
        (["one", "two"], ["two", "one", "one"], 'Extra duplicate item at $[2]: "one".'),
        ({"refund": {"cents": 4900}}, {"refund": {"cents": 9800}}, "At $.refund.cents, expected 4900, observed 9800."),
        ({"same": True}, {"same": 1}, "At $.same, expected true, observed 1."),
        (None, "null", 'Expected null, observed "null".'),
        (["kept", "b"], ["extra", "kept", "b"], 'Extra item at $[0]: "extra".'),
    ],
)
def test_snapshot_details_explain_the_specific_change(expected: JsonValue, observed: JsonValue, detail: str) -> None:
    check = _SnapshotCheck(number=1, name=None, snapshot="ledger", step=None, expected=expected, observed=observed)
    assert detail in snapshot_details(check, False, ReportMessages("en"))


@pytest.mark.parametrize(
    ("expected", "observed", "duplicate"),
    [
        ([{"id": 1, "ok": True}], [{"ok": True, "id": 1}, {"id": 1, "ok": True}], True),
        (["one", "two"], ["one", "one", "two"], True),
        (["one", "two"], ["two", "one", "one"], False),
        (["one", "two"], ["one", "two", "three"], False),
        (["one", "two"], ["one", "one", "one"], False),
        (["one"], ["one", "one", "one"], False),
        ([True], [True, 1], False),
        ([1], [1, 1.0], False),
        ([], ["one"], False),
        ({"amount": 10}, {"amount": 10, "duplicate": 10}, False),
    ],
)
def test_snapshot_diagnosis_requires_one_duplicate_in_unchanged_order(
    expected: JsonValue, observed: JsonValue, duplicate: bool
) -> None:
    check = _SnapshotCheck(
        number=1,
        name=None,
        snapshot="ledger",
        step=None,
        capture_step=0,
        expected=expected,
        observed=observed,
        report=SnapshotReport(duplicate={"en": "Authored diagnosis with {literal}."}),
    )
    diagnosis = "Authored diagnosis with {literal}." if duplicate else None
    assert snapshot_diagnosis(check, ReportMessages("en")) == diagnosis
    assert snapshot_diagnosis(check, ReportMessages("ru")) is None
    assert snapshot_diagnosis(check.model_copy(update={"capture_step": None}), ReportMessages("en")) is None
