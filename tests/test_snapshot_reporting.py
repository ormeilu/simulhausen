import json
import shutil
import sys
from pathlib import Path

import pytest
from pydantic import JsonValue

from simulhausen._report_locale import ReportMessages
from simulhausen._snapshot_report import snapshot_details
from simulhausen.types import _SnapshotCheck

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_refund_snapshot_appears_once_in_detailed_reports_and_cli(pytester: pytest.Pytester) -> None:
    pytester.makeini("[pytest]\npythonpath = .")
    spec = (
        (EXAMPLES / "refund-once.toml")
        .read_text()
        .replace("scripted = true }", "scripted = true, allow_duplicate = true }")
    )
    scenario = pytester.path / "refund.toml"
    scenario.write_text(spec)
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
        assert "Обе выборки пусты." in markdown  # noqa: RUF001
        assert "Совпало записей: 1" in markdown
        assert "The repeated request leaves exactly one refund (снимок `after-repeat`)" in markdown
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
    printed = cli.stdout.str()
    assert "The repeated request leaves exactly one refund (snapshot after-repeat)" in printed
    assert "Expected items: 1 · Observed: 2" in printed
    assert 'Extra duplicate item at $[1]: cents=4900, order="1042".' in printed
    assert printed.count("cents=4900") == 1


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
