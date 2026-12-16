"""Public and private review surfaces share verdicts but have different audiences."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

import simulhausen as sim
from simulhausen.cli import main
from simulhausen.diff import diff_reports
from simulhausen.policy import CaseRule, GatePolicy, evaluate
from simulhausen.reporting import (
    ScenarioRecord,
    deserialize_records,
    serialize_records,
    to_comment,
    to_json,
    to_markdown,
)

QUESTION = "When will the refund arrive?"
WRONG = "Three days."
BASELINE = "Usually within ten business days."
REASON = "The reply promises three days instead of ten business days."
REF = sim.AnswerReference(answer="Allow ten business days.", source="Billing FAQ, section 4")
NAME = "Refund window"
NODE = "faq.py::test_window"


def _record(*, reply: str = WRONG, success: bool = False, question: str = QUESTION) -> ScenarioRecord:
    return ScenarioRecord(
        sim.ScenarioResult(
            name=NAME,
            description="Check the refund deadline.",
            success=success,
            messages=[{"role": "user", "content": question}, {"role": "assistant", "content": reply}],
            verdicts=[
                sim.CriterionVerdict(criterion="Answers directly", reasoning="Yes", status="passed"),
                sim.CriterionVerdict(
                    criterion="States the deadline",
                    reasoning="Correct" if success else REASON,
                    status="passed" if success else "failed",
                ),
            ],
            answer_reference=REF,
        ),
        NODE,
    )


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_failed_answer_compares_actual_responses_and_keeps_reference_separate(locale: str) -> None:
    base = [_record(reply=BASELINE, success=True)]
    head = [_record()]
    raw = to_json(head, evidence=True)
    diff = diff_reports(json.loads(to_json(base)), json.loads(raw))
    public = to_comment(head, comparison=diff, locale=locale)
    detailed = to_markdown(head, comparison=diff, locale=locale)
    shared = to_comment(head, comparison=diff, locale=locale, include_answers=True)
    for value in (QUESTION, WRONG, BASELINE, REASON, REF.answer, REF.source):
        assert value and value not in public
        assert value in detailed and value in shared
    assert "Answers directly" in detailed and "Answers directly" not in shared
    assert shared.count(NAME) == 1
    assert f"| {BASELINE} | {WRONG} |" in shared
    assert "PASS → FAIL" in shared
    assert ("Unknown provenance" if locale == "en" else "Неизвестны условия проверки") in shared
    visible, _, details = shared.partition("<details>")
    assert QUESTION in visible and REASON in visible and shared.count(REASON) == 1
    assert BASELINE in visible and WRONG in visible and REF.answer in details
    assert NODE not in visible and "States the deadline" in details
    assert ("Reference answer" if locale == "en" else "Эталонный ответ") in shared
    assert shared.count("<details>") == shared.count("</details>")
    assert BASELINE not in repr(diff) and BASELINE not in json.dumps(diff.to_dict())
    assert raw == to_json(head, evidence=True)


@pytest.mark.parametrize("mismatch", ["criteria", "question", "previous failure", "no baseline"])
def test_no_misleading_reference_when_an_answer_cannot_be_paired(mismatch: str) -> None:
    base = _record(
        reply=BASELINE,
        success=mismatch != "previous failure",
        question="Something else?" if mismatch == "question" else QUESTION,
    )
    head = _record()
    if mismatch == "criteria":
        base.provenance, head.provenance = {"criteria": "old"}, {"criteria": "new"}
    diff = None if mismatch == "no baseline" else diff_reports(json.loads(to_json([base])), json.loads(to_json([head])))
    note = to_comment([head], comparison=diff, include_answers=True)
    assert BASELINE not in note
    assert "**Agent reply**" in note and WRONG in note and REF.answer in note
    if mismatch == "criteria":
        assert "Changed: criteria" in note
    if mismatch == "previous failure":
        assert "Still failing" in note


@pytest.mark.parametrize("case", ["event", "several turns", "missing question", "omitted", "harness"])
def test_no_answer_card_for_ambiguous_evidence(case: str) -> None:
    record = _record()
    if case == "event":
        record.result.messages[0]["kind"] = "event"
        [record] = deserialize_records(serialize_records([record], _snapshot_details=True))
    elif case == "several turns":
        record.result.messages *= 2
    elif case == "missing question":
        record.result.messages = record.result.messages[1:]
    elif case == "omitted":
        record.result.messages[0]["content"] = "[omitted]"
    else:
        record.result.harness_error = True
    assert "Review answer" not in to_comment([record], include_answers=True)
    assert REF.answer not in to_markdown([record])


def test_cards_escape_untrusted_structure_and_cover_numeric_scores_and_empty_replies() -> None:
    text = "</details>\n/close\n@team #2 [link](https://x) | **reopen**"
    record = _record(question=text, reply="")
    record.result.verdicts = []
    record.result.judge_score = sim.JudgeScore(value=0.1, raw_score=2, threshold=7, passed=False, reasoning=text)
    note = to_comment([record], include_answers=True)
    assert "Empty reply" in note and "2/10 (threshold 7)" in note
    assert note.count("<details>") == note.count("</details>") == 2
    assert "@team" not in note and "[link]" not in note and "&#124;" in note and "\n/close" not in note
    record.result.judge_score = None
    record.result.reasoning = "Missing the deadline"
    record.result.answer_reference = None
    assert record.result.reasoning in to_comment([record], include_answers=True)


def test_tiny_budget_preserves_cases_before_answers() -> None:
    records = [_record(reply="🚀" * 800), _record()]
    records[1].result.name = "Second"
    for limit in (256, 350, 600, 800, 1200, 2048, 8000):
        note = to_comment(records, include_answers=True, max_bytes=limit)
        assert NAME in note and "Second" in note
        assert len(note.encode()) <= limit
        assert note.count("<details>") == note.count("</details>")
        assert note.count("<code>") == note.count("</code>")
    assert "🚀" in note and WRONG in note


def test_gate_pass_still_shows_earliest_failed_trial_in_one_row() -> None:
    bad = _record().result
    good = _record(success=True, reply=BASELINE).result
    attempts = [
        ScenarioRecord(replace(bad if n in (2, 5) else good, trial=n, trials=5, attempt_id=f"run-{n}"), NODE)
        for n in (5, 1, 3, 2, 4)
    ]
    gate = evaluate(GatePolicy(trial_pass_rate=0.6), attempts)
    note = to_comment(attempts, gate=gate, include_answers=True)
    assert "Suite gate: PASS" in note and "Mixed results" in note and "3/5 (minimum 60%)" in note
    assert "Trial 2 of 5" in note and "run-2" in note and "run-5" not in note and note.count(NAME) == 1
    assert "Trial pass threshold met" not in note


def test_passing_single_case_and_critical_failure_without_ordinary_cases() -> None:
    inventory = GatePolicy(scenario=[CaseRule(test_id=NODE, name=NAME, critical=True)])
    records = [_record(success=True)]
    clean = to_comment(records, gate=evaluate(inventory, records))
    assert "PASS" in clean and NAME in clean and "0/0" not in clean and "threshold" not in clean
    failed = [_record()]
    note = to_comment(failed, gate=evaluate(inventory, failed))
    assert "Critical product failure" in note and "0/0" not in note and WRONG not in note
    assert "Critical case unverified" in to_comment([], gate=evaluate(inventory, []))


def test_anonymous_export_overrides_requested_answer_cards_and_baseline() -> None:
    policy = sim.EvidenceExportPolicy(omit_sections=("dialogue", "verdict_reasoning"))
    head = [_record()]
    diff = diff_reports(json.loads(to_json([_record(reply=BASELINE, success=True)])), json.loads(to_json(head)))
    note = to_comment(head, comparison=diff, export_policy=policy, include_answers=True)
    full = to_markdown(head, comparison=diff, export_policy=policy)
    assert "Case 1" in note and NAME not in note and NODE not in note
    for value in [QUESTION, WRONG, BASELINE, REASON, REF.answer]:
        assert value not in note and value not in full


def test_standalone_diff_shares_answers_only_on_request(tmp_path: Path) -> None:
    base, head, output = (tmp_path / name for name in ("base.json", "head.json", "review.md"))
    base.write_text(to_json([_record(reply=BASELINE, success=True)]))
    head.write_text(to_json([_record()]))
    args = ["report", "diff", str(base), str(head), "--comment", str(output)]
    assert main(args) == 0
    assert WRONG not in output.read_text()
    assert main([*args, "--comment-answers"]) == 0
    assert f"| {BASELINE} | {WRONG} |" in output.read_text()


@pytest.mark.parametrize("filtered", [False, True])
def test_pytest_answer_option_end_to_end(pytester: pytest.Pytester, filtered: bool) -> None:
    pytester.makeini("[pytest]\nasyncio_mode=auto\nasyncio_default_fixture_loop_scope=function\n")
    pytester.makepyfile(
        test_faq="""
        import simulhausen as sim

        async def test_window(sim_gate):
            result = await sim.run(
                "Refund window", "Check refund deadline",
                [sim.function_adapter(lambda turn: "Three days.")],
                [sim.user("When will the refund arrive?"), sim.agent(), sim.fail("Too short")],
                answer_reference=sim.AnswerReference(answer="Allow ten business days.", source="Billing FAQ"),
            )
            sim_gate(result)
    """
    )
    flags = [
        "--sim-report-comment=comment.md",
        "--sim-report-md=report.md",
        "--sim-report=out.json",
        "--sim-report-comment-answers",
        "--sim-locale=ru",
    ]
    if filtered:
        pytester.makefile(".toml", policy='[evidence_export]\nomit_sections=["dialogue"]')
        flags += ["--sim-export-policy=policy.toml"]
    result = pytester.runpytest_subprocess("-v", *flags)
    assert result.ret == 1
    assert (REF.answer in result.stdout.str()) == (not filtered)
    if filtered:
        for secret in (QUESTION, WRONG, "Billing FAQ", "Too short", NAME):
            assert secret not in result.stdout.str()
    for name in ("comment.md", "report.md"):
        text = (pytester.path / name).read_text()
        assert (QUESTION in text) == (not filtered)
        assert ("Эталонный ответ" in text) == (not filtered)
        assert (REF.answer in text) == (not filtered)
    assert REF.answer not in (pytester.path / "out.json").read_text()


def test_only_local_edits_are_emphasized_and_control_text_is_inert() -> None:
    base = _record(reply="Возврат | до 10 рабочих дней.\n/close", success=True)
    head = _record(reply="Возврат | до 3 рабочих дней.\n/close")
    comparison = diff_reports(json.loads(to_json([base])), json.loads(to_json([head])))
    note = to_comment([head], comparison=comparison, include_answers=True)
    visible, _, details = note.partition("<details>")
    assert NAME in visible and REASON in visible and NODE not in visible
    assert NODE in details and visible.count("&#124;") == 2 and "/close" not in note
    assert "до <strong>10</strong> рабочих" in visible
    assert "до <strong>3</strong> рабочих" in visible
    for same in ("Same reply.", "x " * 1200):
        report = json.loads(to_json([_record(reply=same, success=True)]))
        head = _record(reply=same)
        comparison = diff_reports(report, json.loads(to_json([head])))
        assert "<strong>" not in to_comment([head], comparison=comparison, include_answers=True)


def test_same_failure_and_mixed_trials_keep_their_own_status() -> None:
    failed = [_record()]
    raw = json.loads(to_json(failed))
    diff = diff_reports(raw, raw)
    assert WRONG in diff.to_comment(include_answers=True)
    assert WRONG not in diff.to_comment()
    mixed = [*failed, _record(success=True)]
    raw = json.loads(to_json(mixed))
    gate = evaluate(GatePolicy(trial_pass_rate=0.5), mixed)
    note = to_comment(mixed, gate=gate, comparison=diff_reports(raw, raw), include_answers=True)
    assert "Suite gate: PASS" in note and "Mixed results" in note and "Still failing" not in note


def test_new_failure_is_visible_ahead_of_existing_failures() -> None:
    previous = [_record() for _ in range(6)]
    for i, record in enumerate(previous):
        record.result.name = f"Known {i}"
    current = [*previous, _record()]
    diff = diff_reports(json.loads(to_json([*previous, _record(success=True)])), json.loads(to_json(current)))
    note = to_comment(current, comparison=diff)
    assert note.index(NAME) < note.index("Known 0") < note.index("More cases") < note.index("Known 5")
    assert "Shortened report" not in note
    digest = to_comment(current, comparison=diff, max_bytes=500)
    assert "Known 5" not in digest and "2 additional cases" in digest and "Shortened report" in digest


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_full_answer_or_digest_at_the_exact_byte_boundary(locale: str) -> None:
    records = [_record(reply="Три дня. 💬")]
    link = "https://ci.example/job/12/artifacts/file/report.md"
    full = to_comment(records, include_answers=True, locale=locale, full_report_url=link)
    size = len(full.encode())
    assert size > len(full) and QUESTION in full and REF.answer in full and link not in full
    for limit in (256, 500, size - 1, size, size + 1):
        output = to_comment(records, include_answers=True, locale=locale, full_report_url=link, max_bytes=limit)
        assert len(output.encode()) <= limit
        assert output.count("<details>") == output.count("</details>")
        if limit >= size:
            assert output == full
        else:
            assert ("Shortened report" if locale == "en" else "Отчёт сокращён") in output
            assert NAME in output and REASON in output
            assert QUESTION not in output and REF.answer not in output
            if limit >= 500:
                assert link in output


def test_private_release_ids_do_not_enter_filtered_note() -> None:
    record = _record()
    diff = diff_reports(json.loads(to_json([_record(success=True)])), json.loads(to_json([record])))
    diff.deltas[0].scenario_id = "private-scenario"
    diff.deltas[0].source_id = "private-source"
    for limit in (256, 60000):
        note = to_comment(
            [record],
            comparison=diff,
            export_policy=sim.EvidenceExportPolicy(omit_sections=("dialogue",)),
            max_bytes=limit,
            include_answers=True,
        )
        assert "Case 1" in note and "private-" not in note and NAME not in note and QUESTION not in note
