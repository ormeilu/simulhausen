import ast
from pathlib import Path
from string import Formatter

import pytest

from simulhausen import (
    _answer_card,
    _comment_budget,
    _console_report,
    _snapshot_report,
    _timing_report,
    cli,
    diff,
    pytest_files,
    pytest_plugin,
    report_fit,
    reporting,
)
from simulhausen._report_locale import _RUSSIAN, ReportMessages
from simulhausen.harbor import judge, transcript


def test_catalog_covers_report_messages_and_keeps_interpolation_fields() -> None:
    messages = (
        set(diff._SUMMARY_LABELS)
        | set(diff._SUMMARY_LABELS.values())
        | set(diff._BASIS_FIELDS)
        | diff._CASE_REASONS
        | diff._POLICY_REASONS
        | {
            "All gate thresholds met",
            "Case requires review",
            "Critical case unverified",
            "Critical case failed",
            "product failure",
            "unverified",
            "UNVERIFIED",
            "passed",
            "failed",
            "inconclusive",
            "Unexpected field {path} = {observed}.",
            "Missing field {path} = {expected}.",
            "At {path}, expected {expected}, observed {observed}.",
            "Item order differs at {path}. Expected {expected}, observed {observed}.",
            "Shared items are in a different order at {path}.",
            "Missing item at {path}: {expected}.",
            "Extra item at {path}: {observed}.",
            "Extra duplicate item at {path}: {observed}.",
        }
    )
    for module in (
        reporting,
        diff,
        pytest_files,
        pytest_plugin,
        judge,
        transcript,
        report_fit,
        _answer_card,
        _console_report,
        _comment_budget,
        _snapshot_report,
        _timing_report,
        cli,
    ):
        source = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        messages.update(
            node.args[0].value
            for node in ast.walk(source)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "msg"
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        )
    assert messages == _RUSSIAN.keys(), (sorted(messages - _RUSSIAN.keys()), sorted(_RUSSIAN.keys() - messages))
    formatter = Formatter()
    for english, russian in _RUSSIAN.items():
        assert english != russian
        expected = {(field, spec, conv) for _, field, spec, conv in formatter.parse(english) if field}
        actual = {(field, spec, conv) for _, field, spec, conv in formatter.parse(russian) if field}
        assert actual == expected, english


def test_programmatic_reports_reject_unsupported_locale() -> None:
    with pytest.raises(ValueError, match="unsupported report locale"):
        reporting.to_comment([], locale="de")
    with pytest.raises(ValueError, match="unsupported report locale"):
        diff.diff_reports({}, {}).to_text(locale="de")
    assert ReportMessages("ru").text("Custom evidence {payload}") == "Custom evidence {payload}"


@pytest.mark.parametrize(
    ("locale", "label"), [("en", "Download report and attempt files"), ("ru", "Скачать отчёт и файлы попыток")]
)
def test_archive_link_uses_the_comment_locale_and_byte_budget(locale: str, label: str) -> None:
    body = reporting.REPORT_MARKER + "\n" + "💬" * 70 + "\n"
    url = "https://ci.example/artifacts/123"
    expected = f"{body}\n[{label}](<{url}>)\n"
    limit = len(expected.encode())
    assert reporting.with_artifact_link(body, url, locale=locale, max_bytes=limit) == expected
    assert reporting.with_artifact_link(body, url, locale=locale, max_bytes=limit - 1) == body
    assert reporting.with_artifact_link(body, "", locale=locale) == body
    assert reporting.with_artifact_link(body, "file:///tmp/report", locale=locale) == body
