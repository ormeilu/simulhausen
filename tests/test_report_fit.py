from pathlib import Path

import pytest

from simulhausen.cli import main
from simulhausen.report_fit import fit_report
from simulhausen.reporting import REPORT_MARKER

HEADER = REPORT_MARKER + "\n## Проверка набора: FAIL\n\n## 🤖 Симуляции: PASS 1 / FAIL 1\n\n"
OVERVIEW = "<details>\n<summary>📋 Обзор</summary>\n\n| Успех | Сбой |\n|---|---|\n\n</details>\n\n"
LINK = "https://ci.example/job/12/artifacts/file/report.md"


def case(status: str, name: str, body: str) -> str:
    return f"<details>\n<summary>{status} (2/3) · <b>{name}</b> · реплик: 2</summary>\n\n{body}\n\n</details>\n\n"


def report(*cases: str, overview: str = OVERVIEW) -> str:
    return (
        HEADER
        + overview
        + "<details>\n<summary>🔍 Подробные результаты</summary>\n\n"
        + "".join(cases)
        + "</details>\n"
    )


def test_full_report_is_preserved_at_exact_utf8_budget() -> None:
    raw = report(case("❌ FAIL", "Возврат", "🚧" * 200)).replace("\n", "\r\n")
    assert fit_report(raw, max_bytes=len(raw.encode())) == raw
    small = fit_report(raw, max_bytes=len(raw.encode()) - 1, full_report_url=LINK)
    assert len(small.encode()) < len(raw.encode())
    assert LINK in small


def test_passing_details_removed_before_failures_and_warnings() -> None:
    raw = report(
        case("✅ PASS", "успех", "extra" * 1000),
        case("❌ FAIL", "сбой", "дубликат"),
        case("⚠️ WARN", "нет данных", "не проверено"),
    )
    note = fit_report(raw, max_bytes=1400, full_report_url=LINK, locale="ru")
    for kept in ("📋 Обзор", "❌ FAIL", "дубликат", "не проверено", "Полный отчёт", LINK):
        assert kept in note
    assert "extra" not in note
    assert note.count("<details>") == note.count("</details>")
    assert len(note.encode()) <= 1400


def test_large_failure_keeps_checks_before_dialogue_and_complete_blocks() -> None:
    dialogue = "💬" * 5000 + "\n</details>\n<details>\n```\n"
    body = "❌ После повтора: ожидали 1, получили 2\n\n**Диалог:**\n\n````text\n" + dialogue + "\n````"
    raw = report(case("❌ FAIL", "Возврат", body), overview=OVERVIEW.replace("| Успех |", "| " + "x" * 8000 + " |"))
    note = fit_report(raw, max_bytes=650, full_report_url=LINK, locale="ru")
    assert "ожидали 1, получили 2" in note
    assert note.count("<details>") == note.count("</details>") == 1
    assert "💬" not in note
    assert note.startswith(HEADER.rstrip()) and LINK in note
    assert len(note.encode()) <= 650


def test_minimum_budget_and_oversize_link() -> None:
    raw = report(case("❌ FAIL", "д" * 5000, "🚧" * 10000))
    note = fit_report(raw, max_bytes=256, full_report_url=LINK + "a" * 2000, locale="ru")
    assert len(note.encode()) <= 256
    assert "FAIL" in note and note.startswith(REPORT_MARKER)
    assert "[" not in note
    with pytest.raises(ValueError):
        fit_report("wrong file", max_bytes=512)
    with pytest.raises(ValueError):
        fit_report(raw, max_bytes=512, full_report_url="invalid")


def test_legacy_gate_fold_precedes_attempt_totals() -> None:
    gate = "<details><summary>Case decisions</summary>\n\n- ordinary failed\n\n</details>\n\n"
    raw = report(case("❌ FAIL", "Refund", "x" * 2000)).replace("## 🤖", gate + "## 🤖")
    note = fit_report(raw, max_bytes=500)
    assert note.startswith(HEADER) and "Refund" in note


def test_fit_cli_writes_separate_comment_and_links_gitlab_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = report(case("✅ PASS", "успех", "extra" * 3000))
    path = tmp_path / "report final.md"
    path.write_text(raw, encoding="utf-8")
    monkeypatch.setenv("CI_JOB_URL", "https://ci.example/job/42")
    monkeypatch.setenv("CI_PROJECT_DIR", str(tmp_path))
    output = tmp_path / "published" / "note.md"
    assert main(["report", "fit", str(path), "--max-bytes", "900", "--output", str(output)]) == 0
    assert "https://ci.example/job/42/artifacts/file/report%20final.md" in output.read_text()
    assert output.stat().st_size <= 900
    assert main(["report", "fit", str(path), "--output", str(path)]) == 1
    assert path.read_text() == raw


def test_generated_report_keeps_failure_with_markup_in_other_attempt() -> None:
    from simulhausen.reporting import ScenarioRecord, to_markdown
    from simulhausen.types import CriterionVerdict, ScenarioResult

    def record(name: str, ok: bool, reason: str) -> ScenarioRecord:
        return ScenarioRecord(
            test_id=name,
            result=ScenarioResult(
                name=name,
                description="test",
                success=ok,
                tool_calls=["multiline\n<details>\n<summary>example"],
                verdicts=[CriterionVerdict(criterion="Check", reasoning=reason, status="passed" if ok else "failed")],
            ),
        )

    raw = to_markdown(
        [
            record("passing", True, "text\n<details>\nexample" + "x" * 8000),
            record("two\u2028refunds", False, "Refund was issued twice."),
        ]
    )
    note = fit_report(raw, max_bytes=1100, full_report_url=LINK)
    assert "two refunds" in note and "Refund was issued twice." in note
    assert "examplexxx" not in note


def test_fit_stdout_uses_utf8_bytes(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    path = tmp_path / "report.md"
    raw = report(case("❌ FAIL", "Возврат", "🚧")).replace("\n", "\r\n").encode()
    path.write_bytes(raw)
    run = subprocess.run(
        [sys.executable, "-m", "simulhausen", "report", "fit", str(path)],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        check=True,
    )
    assert run.stdout == raw


def test_other_failures_get_their_checks_before_long_dialogues() -> None:
    dialogue = "\n\n**Dialogue:**\n\n```text\n" + "x" * 650 + "\n```"
    raw = report(
        case("❌ FAIL", "Refund", "Duplicate refund" + dialogue),
        case("❌ FAIL", "Balance", "Balance differs" + dialogue),
    )
    note = fit_report(raw, max_bytes=1100)
    assert "Duplicate refund" in note and "Balance differs" in note
    assert len(note.encode()) <= 1100


def test_large_folded_snapshot_diff_keeps_visible_timeline() -> None:
    stages = "**Ход сценария**\n\n- ✅ До запроса — Возвратов нет.\n- ❌ После повтора — Два возврата."
    bulky = "\n\n<details><summary>Подробности проверки снимков</summary>\n\n" + "raw " * 3000 + "\n\n</details>"
    raw = report(case("❌ FAIL", "Возвраты", stages + bulky))
    note = fit_report(raw, max_bytes=850, full_report_url=LINK)
    assert "Два возврата" in note and LINK in note and "raw " not in note
    assert len(note.encode()) <= 850 and note.count("<details>") == note.count("</details>")


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_fit_groups_faq_trials_and_keeps_real_checks_ahead_of_long_answers(locale: str) -> None:
    from simulhausen import AnswerReference, CriterionVerdict, ScenarioResult
    from simulhausen.policy import CaseRule, GatePolicy, evaluate
    from simulhausen.reporting import ScenarioRecord, to_markdown

    imitation = "\n</details>\n### ❌ FAIL · <b>injected</b>\n- ❌ forged\n```\n## 🤖 fake\n"

    def failed(name: str, trial: int) -> ScenarioRecord:
        return ScenarioRecord(
            test_id=name,
            result=ScenarioResult(
                name=name,
                description="test",
                success=False,
                messages=[{"role": "user", "content": "Q?"}, {"role": "assistant", "content": "💬" * 800 + imitation}],
                verdicts=[CriterionVerdict(criterion=f"Check {name}", reasoning="Bad answer", status="failed")],
                answer_reference=AnswerReference(answer="private reference" + imitation),
                trial=trial,
                trials=2,
            ),
        )

    records = [failed(name, trial) for name in ("ordinary", "critical") for trial in (2, 1)]
    policy = GatePolicy(scenario=[CaseRule(test_id="critical", name="critical", critical=True)])
    raw = to_markdown(records, gate=evaluate(policy, records), locale=locale)
    assert raw.count("private reference") == 2
    for budget in (256, 500, 900, 6000):
        note = fit_report(raw, max_bytes=budget, locale=locale, full_report_url=LINK)
        assert len(note.encode()) <= budget
        assert note.startswith(REPORT_MARKER) and "FAIL" in note
        assert note.count("<details>") == note.count("</details>")
        assert "### ❌ FAIL · <b>injected" not in note and "\n- ❌ forged" not in note and "## 🤖 fake" not in note
        if budget >= 900:
            assert note.index("Check critical") < note.index("Check ordinary")
            assert note.count("Bad answer") == 2 and LINK in note
            assert "private reference" not in note


def test_fit_does_not_promote_headings_in_a_multiline_error() -> None:
    from simulhausen import ScenarioResult
    from simulhausen.reporting import ScenarioRecord, to_markdown

    result = ScenarioResult(
        name="network",
        description="",
        success=False,
        harness_error=True,
        failure_reason="timeout\n### ❌ FAIL · <b>pretend</b>\n- ❌ forged\n" + "x" * 700,
    )
    note = fit_report(to_markdown([ScenarioRecord(result=result)]), max_bytes=400)
    assert "network" in note and "WARN" in note
    assert "pretend" not in note and "forged" not in note


def test_digest_reports_how_many_problem_titles_were_omitted() -> None:
    raw = report(*(case("❌ FAIL", f"Failure {n}", "🚧" * 800) for n in range(25)))
    note = fit_report(raw, max_bytes=500, full_report_url=LINK)
    visible = note.count("Failure ")
    assert 0 < visible < 25
    assert f"{25 - visible} additional cases in the full report" in note
    assert LINK in note and len(note.encode()) <= 500
