import json
import re
from dataclasses import replace
from pathlib import Path

import pytest
from agno.models.message import MessageReferences
from agno.models.response import ToolExecution

import simulhausen as sim
from simulhausen.policy import CaseRule, GatePolicy, evaluate
from simulhausen.reporting import (
    FAILURE_REASON_LIMIT,
    REPORT_MARKER,
    Collector,
    ScenarioRecord,
    SummaryStats,
    collector,
    deserialize_records,
    progress_bar,
    render_console,
    serialize_records,
    status_emoji,
    summarize,
    to_comment,
    to_json,
    to_markdown,
)
from simulhausen.types import CriterionVerdict, JudgeCall, JudgeScore, ScenarioResult, ScenarioStatus


@pytest.fixture(autouse=True)
def _no_ci_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CI_JOB_URL", "GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)


def _verdict(status: str, criterion: str = "criterion") -> CriterionVerdict:
    return CriterionVerdict.model_validate({"criterion": criterion, "reasoning": "because", "status": status})


def _result(
    name: str = "scenario",
    *,
    success: bool = True,
    failure_reason: str | None = None,
    harness_error: bool = False,
    verdicts: list[CriterionVerdict] | None = None,
    judge_score: JudgeScore | None = None,
    reasoning: str | None = None,
) -> ScenarioResult:
    return ScenarioResult(
        name=name,
        description="description",
        success=success,
        verdicts=[_verdict("passed" if success else "failed")] if verdicts is None else verdicts,
        judge_score=judge_score,
        messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}],
        tool_calls=["tool_a", "tool_b"],
        turns=1,
        reasoning=reasoning,
        failure_reason=failure_reason,
        harness_error=harness_error,
        total_time=2.5,
        agent_time=1.0,
        judge_time=0.75,
        simulator_time=0.5,
    )


def _records(*results: ScenarioResult) -> list[ScenarioRecord]:
    return [
        ScenarioRecord(result=result, test_id=f"test_file.py::test_{index}") for index, result in enumerate(results)
    ]


def _stats(passed: int, warned: int, failed: int) -> SummaryStats:
    return SummaryStats(
        total=passed + warned + failed,
        passed=passed,
        warned=warned,
        turns_total=0,
        tool_calls_total=0,
        unique_tools=[],
        criteria_total=0,
        criteria_passed=0,
        criteria_inconclusive=0,
        script_errors=0,
        total_time=0.0,
        agent_time=0.0,
    )


MIXED = (
    _result("passes"),
    _result("fails", success=False, failure_reason="assertion in script: x | y"),
    _result("harness", success=False, failure_reason="harness failure: boom", harness_error=True),
    _result("unverified", success=False, verdicts=[_verdict("inconclusive")]),
)


# -- summarize ----------------------------------------------------------------


def test_summarize_counts() -> None:
    stats = summarize(_records(_result(), _result(success=False, failure_reason="assertion in script: x")))

    assert (stats.total, stats.passed, stats.failed, stats.warned) == (2, 1, 1, 0)
    assert stats.pass_rate == 50.0
    assert (stats.criteria_total, stats.criteria_passed, stats.criteria_inconclusive) == (2, 1, 0)
    assert stats.tool_calls_total == 4
    assert stats.unique_tools == ["tool_a", "tool_b"]
    assert stats.script_errors == 1
    assert stats.turns_total == 2
    assert (stats.total_time, stats.agent_time) == (5.0, 2.0)
    assert (stats.judge_time, stats.simulator_time) == (1.5, 1.0)


def test_summarize_counts_inconclusive_criteria_and_excludes_warn_from_the_pass_rate() -> None:
    stats = summarize(_records(*MIXED))

    assert (stats.total, stats.passed, stats.failed, stats.warned) == (4, 1, 1, 2)
    assert stats.judged == 2
    assert stats.pass_rate == 50.0
    assert stats.criteria_inconclusive == 1
    assert stats.criteria_total == 4
    assert stats.script_errors == 1, "a harness failure is not a script error"


def test_summarize_keeps_unique_tools_in_first_seen_order() -> None:
    first, second = _result(), _result()
    first.tool_calls, second.tool_calls = ["b", "a", "b"], ["c", "a"]

    assert summarize(_records(first, second)).unique_tools == ["b", "a", "c"]


def test_summarize_empty_records() -> None:
    stats = summarize([])

    assert (stats.total, stats.judged, stats.pass_rate) == (0, 0, 0.0)


def test_only_warnings_give_a_zero_pass_rate() -> None:
    assert summarize(_records(_result(success=False, harness_error=True))).pass_rate == 0.0


# -- progress bar and emoji ---------------------------------------------------


@pytest.mark.parametrize(
    ("passed", "warned", "failed", "expected"),
    [
        (175, 0, 0, "▓▓▓▓▓▓▓▓▓▓"),
        (154, 0, 21, "▓▓▓▓▓▓▓▓▓░"),
        (2, 0, 1, "▓▓▓▓▓▓▓░░░"),
        (174, 0, 1, "▓▓▓▓▓▓▓▓▓░"),
        (1, 0, 174, "▓░░░░░░░░░"),
        (0, 0, 175, "░░░░░░░░░░"),
        (1, 1, 1, "▓▓▓▓▒▒▒░░░"),
        (100, 50, 25, "▓▓▓▓▓▓▒▒▒░"),
        (1, 1, 98, "▓▒░░░░░░░░"),
        (0, 4, 0, "▒▒▒▒▒▒▒▒▒▒"),
        (0, 0, 0, "░░░░░░░░░░"),
    ],
)
def test_progress_bar_shape(passed: int, warned: int, failed: int, expected: str) -> None:
    assert progress_bar(_stats(passed, warned, failed)) == expected


def test_progress_bar_is_always_ten_cells_and_never_hides_a_category() -> None:
    for passed in range(0, 14):
        for warned in range(0, 14):
            for failed in range(0, 14):
                if passed + warned + failed == 0:
                    continue
                bar = progress_bar(_stats(passed, warned, failed))
                assert len(bar) == 10, (passed, warned, failed)
                for char, count in (("▓", passed), ("▒", warned), ("░", failed)):
                    assert (char in bar) == (count > 0), (passed, warned, failed)


def test_progress_bar_counts_one_in_a_thousand() -> None:
    assert progress_bar(_stats(999, 0, 1)) == "▓▓▓▓▓▓▓▓▓░"


@pytest.mark.parametrize(
    ("passed", "warned", "failed", "expected"),
    [
        (175, 0, 0, "🟢"),
        (174, 0, 1, "🟢"),
        (158, 0, 17, "🟢"),
        (154, 0, 21, "🟡"),
        (140, 0, 35, "🟡"),
        (108, 0, 67, "🔴"),
        (0, 0, 3, "🔴"),
        (10, 5, 0, "🟡"),
        (56, 113, 6, "🟡"),
        (3, 9, 7, "🔴"),
    ],
)
def test_status_emoji_bands(passed: int, warned: int, failed: int, expected: str) -> None:
    assert status_emoji(_stats(passed, warned, failed)) == expected


# -- markdown -----------------------------------------------------------------


def test_markdown_structure() -> None:
    md = to_markdown(_records(_result("passes"), _result("fails", success=False, failure_reason="boom | bang")))

    assert md.startswith(REPORT_MARKER + "\n")
    assert "## 🤖 Simulations: 🔴 50% ▓▓▓▓▓░░░░░ · PASS 1 / FAIL 1\n" in md
    assert "<summary>📋 <b>Scenario overview</b> (2)</summary>" in md
    assert "| passes | ✅ PASS | 1/1 | 1 | 2.5s | `tool_a` → `tool_b` |" in md
    assert "<summary>✅ PASS (1/1) · <b>passes</b> · 1 turn(s)</summary>" in md
    assert "<summary>❌ FAIL (0/1) · <b>fails</b> · 1 turn(s)</summary>" in md
    assert "<pre><code>boom | bang</code></pre>" in md
    assert "**Script/runtime error:**" in md
    assert "- ✅ criterion: _because_" in md
    assert "- ❌ criterion: _because_" in md
    assert "**Tools:** `tool_a` → `tool_b`" in md
    assert "```text\nUser: hi\nAgent: hello\n```" in md
    assert "### 📊 Summary" in md
    assert "| Pass rate | **50%** (PASS 1 / FAIL 1 of 2 judged) |" in md
    assert "| Time | 5.0s total: 2.0s in the agent, 1.5s in the judge, 1.0s in the user simulator |" in md
    assert "<details open>" not in md


def test_markdown_details_are_nested_and_balanced() -> None:
    md = to_markdown(_records(_result("a"), _result("b", success=False)))

    assert md.count("<details>") == md.count("</details>") == 4
    assert "<summary>🔍 <b>Detailed results</b> (2)</summary>" in md
    assert md.index("</details>\n\n### 📊 Summary") > md.index("<b>b</b>")


def test_markdown_warn_is_kept_apart_from_fail() -> None:
    md = to_markdown(_records(_result("passes"), *MIXED[2:3]))

    assert "🟡 100% ▓▓▓▓▓▒▒▒▒▒ · PASS 1 / FAIL 0 · ⚠️ WARN 1" in md
    assert "⚠️ WARN (0/1) · <b>harness</b>" in md
    assert "**Harness failure (WARN, not an agent failure):**" in md
    assert (
        "| ⚠️ WARN (not verified) | 1 of 2: harness failure or inconclusive criteria; not counted in the pass rate |"
        in md
    )


def test_markdown_shows_inconclusive_criteria() -> None:
    md = to_markdown(_records(MIXED[3]))

    assert "- ❔ criterion: _because_" in md
    assert "| Judge criteria | 0/1 passed, 1 inconclusive |" in md
    assert "⚠️ WARN" in md


def test_markdown_failure_block_escapes_html_and_truncates() -> None:
    reason = "<b>&" + "x" * (FAILURE_REASON_LIMIT + 100)
    md = to_markdown(_records(_result(success=False, failure_reason=reason)))

    assert "<pre><code>&lt;b&gt;&amp;" in md
    assert "<b>&x" not in md
    assert "x" * (FAILURE_REASON_LIMIT - 4) in md
    assert "x" * (FAILURE_REASON_LIMIT - 3) not in md
    assert "\n… (truncated)</code></pre>" in md


def test_markdown_failure_block_keeps_a_short_reason_intact() -> None:
    md = to_markdown(_records(_result(success=False, failure_reason="a" * FAILURE_REASON_LIMIT)))

    assert "a" * FAILURE_REASON_LIMIT + "</code></pre>" in md
    assert "truncated" not in md


def test_markdown_escapes_names_and_pipes() -> None:
    md = to_markdown(_records(_result("a | <b> & c")))

    assert "| a \\| &lt;b&gt; &amp; c |" in md
    assert "<b>a | &lt;b&gt; &amp; c</b>" in md


def test_markdown_shows_judge_summary_and_score() -> None:
    score = JudgeScore(value=0.3, raw_score=3, threshold=7, passed=False, reasoning="too vague")
    md = to_markdown(_records(_result(success=False, reasoning="line one\nline two", judge_score=score)))

    assert "**Judge summary:** _line one line two_" in md
    assert "**Judge score:** ❌ 3/10 (threshold 7) (_too vague_)" in md


def test_markdown_judge_score_without_reasoning() -> None:
    score = JudgeScore(value=1.0, raw_score=10, threshold=7, passed=True)
    md = to_markdown(_records(_result(judge_score=score)))

    assert "**Judge score:** ✅ 10/10 (threshold 7)\n" in md


def test_markdown_uses_the_configured_role_names() -> None:
    sim.configure(user_name="Customer", agent_name="Ellie")

    md = to_markdown(_records(_result()))

    assert "Customer: hi\nEllie: hello" in md


def test_markdown_without_tools_or_verdicts_or_messages() -> None:
    bare = ScenarioResult(name="bare", description="", success=True)

    md = to_markdown(_records(bare))

    assert "| bare | ✅ PASS | 0/0 | 0 | 0.0s | - |" in md
    assert "**Criteria:**" not in md
    assert "**Dialogue:**" not in md
    assert "| Tool calls | 0 (-) |" in md


def test_markdown_ci_job_url_from_gitlab(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI_JOB_URL", "https://gitlab.example.com/g/p/-/jobs/7")
    monkeypatch.setenv("GITHUB_RUN_ID", "1")

    assert "\nCI job: https://gitlab.example.com/g/p/-/jobs/7\n" in to_markdown(_records(_result()))


def test_markdown_ci_job_url_from_github(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "ormeilu/simulhausen")
    monkeypatch.setenv("GITHUB_RUN_ID", "99")

    assert "\nCI job: https://github.com/ormeilu/simulhausen/actions/runs/99\n" in to_markdown(_records(_result()))


def test_markdown_ci_job_url_needs_all_github_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_RUN_ID", "99")

    assert "CI job" not in to_markdown(_records(_result()))


# -- json and serialization ---------------------------------------------------


def test_to_json_shape() -> None:
    payload = json.loads(to_json(_records(*MIXED)))

    assert {key: payload[key] for key in ("total", "passed", "failed", "warned", "pass_rate")} == {
        "total": 4,
        "passed": 1,
        "failed": 1,
        "warned": 2,
        "pass_rate": 50.0,
    }
    assert [s["status"] for s in payload["scenarios"]] == ["pass", "fail", "warn", "warn"]
    first = payload["scenarios"][0]
    assert first["tool_calls"] == ["tool_a", "tool_b"]
    assert first["verdicts"][0]["status"] == "passed"
    assert first["messages"][0] == {"role": "user", "content": "hi"}
    assert first["test_id"] == "test_file.py::test_0"


def test_to_json_keeps_non_ascii_text_and_rounds_the_pass_rate() -> None:
    records = _records(_result("café ✓"), _result("naïve", success=False), _result("Zürich", success=False))

    text = to_json(records)

    assert "café ✓" in text
    assert json.loads(text)["pass_rate"] == 33.33


def test_to_json_of_nothing() -> None:
    assert json.loads(to_json([])) == {
        "total": 0,
        "passed": 0,
        "failed": 0,
        "warned": 0,
        "pass_rate": 0.0,
        "usage": None,
        "reliability": [],
        "scenarios": [],
    }


def test_records_survive_the_xdist_round_trip() -> None:
    score = JudgeScore(value=0.5, raw_score=6, threshold=7, passed=False, reasoning="meh")
    records = _records(*MIXED, _result("scored", success=False, judge_score=score, reasoning="why"))
    records.append(ScenarioRecord(result=_result("untied"), test_id=None))

    payload = serialize_records(records)

    assert deserialize_records(json.loads(json.dumps(payload))) == records


def _judge_call() -> JudgeCall:
    return JudgeCall(
        criteria=["criterion"],
        verdicts=[_verdict("passed")],
        summary="fine",
        additional_context="db: row 1",
        messages_count=2,
        references=[MessageReferences(query="q", references=[{"content": "policy"}], time=0.1)],
        tool_executions=[ToolExecution(tool_name="lookup", tool_args={"id": 1}, result="found", created_at=7)],
        time=0.25,
    )


def test_to_json_leaves_the_judge_evidence_out_by_default() -> None:
    records = _records(replace(_result(), judge_calls=[_judge_call()]))

    [scenario] = json.loads(to_json(records))["scenarios"]

    assert "judge_calls" not in scenario
    assert (scenario["judge_time"], scenario["simulator_time"]) == (0.75, 0.5)


def test_to_json_with_evidence_writes_every_judge_call() -> None:
    records = _records(replace(_result(), judge_calls=[_judge_call()]))

    [scenario] = json.loads(to_json(records, evidence=True))["scenarios"]

    [call] = scenario["judge_calls"]
    assert call["criteria"] == ["criterion"]
    assert call["additional_context"] == "db: row 1"
    assert call["messages_count"] == 2
    assert call["references"] == [{"query": "q", "references": [{"content": "policy"}], "time": 0.1}]
    assert call["tool_executions"][0]["tool_args"] == {"id": 1}
    assert call["tool_executions"][0]["result"] == "found"
    assert call["verdicts"][0]["status"] == "passed"
    assert (call["summary"], call["time"]) == ("fine", 0.25)


def test_judge_calls_survive_the_xdist_round_trip() -> None:
    records = _records(replace(_result(), judge_calls=[_judge_call(), JudgeCall(criteria=["bare"])]))

    payload = serialize_records(records, evidence=True)

    assert deserialize_records(json.loads(json.dumps(payload))) == records


def test_deserialize_accepts_a_minimal_payload() -> None:
    [record] = deserialize_records([{"name": "n", "success": True}])

    assert record.test_id is None
    assert record.result == ScenarioResult(name="n", description="", success=True)


def test_deserialize_normalises_message_roles() -> None:
    [record] = deserialize_records(
        [
            {
                "name": "n",
                "success": True,
                "messages": [{"role": "assistant", "content": 1}, {"role": "tool", "content": "x"}],
            }
        ]
    )

    assert record.result.messages == [{"role": "assistant", "content": "1"}, {"role": "user", "content": "x"}]


# -- collector ----------------------------------------------------------------


def test_collector_ties_results_to_the_current_test() -> None:
    local = Collector()
    local.add(_result("outside"))
    local.set_current_test("test_file.py::test_a")
    local.add(_result("inside"))

    assert [r.test_id for r in local.records] == [None, "test_file.py::test_a"]


def test_collector_drops_a_tests_records_before_a_rerun() -> None:
    local = Collector()
    local.set_current_test("node1")
    local.add(_result("first attempt", success=False))
    local.set_current_test("node2")
    local.add(_result("other test"))

    local.drop_test_records("node1")
    local.set_current_test("node1")
    local.add(_result("second attempt"))

    assert [r.result.name for r in local.records] == ["other test", "second attempt"]


def test_collector_groups_by_status() -> None:
    local = Collector()
    for result in MIXED:
        local.add(result)

    assert [r.result.name for r in local.passed] == ["passes"]
    assert [r.result.name for r in local.failed] == ["fails"]
    assert [r.result.name for r in local.warned] == ["harness", "unverified"]
    assert all(r.result.status is ScenarioStatus.WARN for r in local.warned)

    local.clear()
    assert local.records == []


def test_the_global_collector_is_the_one_run_feeds() -> None:
    assert collector.records == []


# -- console ------------------------------------------------------------------


def test_render_console_prints_the_table_and_summary(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "400")
    score = JudgeScore(value=0.2, raw_score=2, threshold=7, passed=False)

    render_console(_records(*MIXED, _result("scored", success=False, judge_score=score, reasoning="judge says no")))

    out = capsys.readouterr().out
    assert "Simulations: 1/3 passed (33%), WARN 2" in out
    for name in ("passes", "fails", "harness", "unverified", "scored"):
        assert name in out
    for label in ("PASS", "FAIL", "WARN"):
        assert label in out
    assert "assertion in script: x | y" in out
    assert "judge score 2/10 (threshold 7)" in out
    assert "judge says no" in out
    assert "1. tool_a" in out
    assert "User: hi" in out
    assert re.search(
        r"Summary: pass rate 33% \(1 passed / 2 failed of 3 judged\); 2 not verified \(WARN\) of 5 total", out
    )
    assert "criteria 1/5 passed (1 inconclusive)" in out


def test_render_console_with_bare_results(capsys: pytest.CaptureFixture[str]) -> None:
    render_console(_records(ScenarioResult(name="bare", description="", success=True)))

    out = capsys.readouterr().out
    assert "bare" in out
    assert "Simulations: 1/1 passed (100%)" in out
    assert ", WARN" not in out


def test_render_console_keeps_square_brackets_in_user_text(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "400")
    result = _result(
        "[smoke] refund",
        success=False,
        failure_reason="expected [a, b] but got [/c]",
        verdicts=[_verdict("failed", "mentions [search] results")],
    )

    render_console(_records(result))

    out = capsys.readouterr().out
    assert "[smoke] refund" in out
    assert "expected [a, b] but got [/c]" in out
    assert "mentions [search] results" in out


def test_russian_reports_translate_labels_and_keep_user_content(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "400")
    sim.configure(user_name="QA user", agent_name="Agent Under Test")
    result = _result(
        "Scenario | <customer>",
        success=False,
        failure_reason="No response [from target]",
        reasoning="Judge summary from the model",
        verdicts=[_verdict("failed", "Must greet User")],
    )
    result.attempt_id = "attempt-id"
    records = _records(result)
    gate = evaluate(
        GatePolicy(scenario=[CaseRule(test_id="test_file.py::test_0", name=result.name, critical=True)]), records
    )
    machine_json = to_json(records, gate=gate)

    markdown = to_markdown(records, gate=gate, locale="ru")
    assert markdown.startswith(REPORT_MARKER + "\n## Проверка набора: FAIL")
    assert "📋 <b>Обзор сценариев</b>" in markdown
    assert "### 📊 Итоги" in markdown
    assert "<b>Scenario | &lt;customer&gt;</b>" in markdown
    assert "Критический сценарий test_file.py::test_0 / Scenario \\| &lt;customer&gt;: сбой продукта" in markdown
    assert "No response [from target]" in markdown
    assert "Must greet User" in markdown
    assert "**Вывод судьи:** _Judge summary from the model_" in markdown
    assert "QA user: hi\nAgent Under Test: hello" in markdown

    comment = to_comment(records, gate=gate, locale="ru")
    assert "Попытки: 0 PASS, 1 FAIL, 0 WARN." in comment
    assert "Критический сбой продукта" in comment
    assert "(попытка <code>attempt-id</code>)" in comment
    assert "Must greet User" not in comment
    assert "No response [from target]" not in comment

    render_console(records, gate=gate, locale="ru")
    terminal = capsys.readouterr().out
    assert "Симуляции: успешно 0/1 (0%)" in terminal
    assert "Критерии и оценки судьи" in terminal
    assert "Итоги: доля успешных" in terminal
    assert "No response [from target]" in terminal
    assert to_markdown(records, gate=gate) == to_markdown(records, gate=gate, locale="en")
    assert to_json(records, gate=gate) == machine_json


def test_russian_reports_preserve_custom_gate_messages_that_match_catalog_keys() -> None:
    records = _records(_result(success=False))
    gate = evaluate(GatePolicy(), records)
    [case] = gate.cases
    gate = replace(gate, reasons=["Summary"], cases=[replace(case, reason="Unknown provenance")])

    markdown = to_markdown(records, gate=gate, locale="ru")
    assert "- Summary\n" in markdown
    assert "(Unknown provenance)" in markdown
    comment = to_comment(records, gate=gate, locale="ru")
    assert "\nSummary\n" in comment
    assert "- Unknown provenance:" in comment


# -- usage and trials ---------------------------------------------------------


def _trial_records() -> list[ScenarioRecord]:
    flaky = [replace(_result("flaky", success=index != 2), trial=index, trials=3) for index in (1, 2, 3)]
    steady = [replace(_result("steady"), trial=index, trials=2) for index in (2, 1)]
    unverified = replace(_result("shaky", success=False, verdicts=[_verdict("inconclusive")]), trial=1, trials=1)
    single = replace(_result("single"), usage=sim.Usage(1000, 234, requests=3, cost=0.0123))
    flaky[0] = replace(flaky[0], usage=sim.Usage(10, 5))
    records = _records(single)
    records += [ScenarioRecord(result=result, test_id="t.py::test_trials") for result in (*flaky, *steady, unverified)]
    return records


def test_summarize_groups_trials_and_sums_usage() -> None:
    stats = summarize(_trial_records())

    assert stats.usage == sim.Usage(1010, 239, 1249, requests=3, cost=0.0123)
    assert [(group.name, group.trials, group.passed) for group in stats.reliability] == [
        ("flaky", 3, 2),
        ("steady", 2, 2),
        ("shaky", 1, 0),
    ]
    assert [result.trial for result in stats.reliability[1].results] == [1, 2]
    assert stats.flaky == 1
    assert summarize(_records(_result())).usage is None
    assert summarize(_records(_result())).reliability == []


def test_the_same_name_in_two_tests_is_two_groups() -> None:
    records = [
        ScenarioRecord(result=replace(_result("same"), trial=1, trials=1), test_id=test_id)
        for test_id in ("a.py::one", "b.py::two")
    ]

    assert len(summarize(records).reliability) == 2


def test_markdown_shows_usage_trials_and_reliability() -> None:
    text = to_markdown(_trial_records())

    assert "| flaky (trial 2/3) | ❌ FAIL |" in text
    assert "<b>flaky (trial 1/3)</b>" in text
    assert "**Agent usage:** 15 tokens (10 in / 5 out)" in text
    assert "<summary>🎲 <b>Reliability over trials</b> (3 scenario(s), 1 flaky)</summary>" in text
    assert "| flaky 🎲 | 3 | 2 | 1 | 0 | 67% | 0.00 |" in text
    assert "| steady | 2 | 2 | 0 | 0 | 100% | 1.00 |" in text
    assert "| shaky | 1 | 0 | 0 | 1 | - | - |" in text
    assert "| Agent usage | 1,249 tokens (1,010 in / 239 out), 3 model request(s), $0.0123 |" in text
    russian = to_markdown(_trial_records(), locale="ru")
    assert "1\u202f249 ток. (вход: 1\u202f010 / выход: 239)" in russian
    assert "$0,0123" in russian
    assert "| flaky 🎲 | 3 | 2 | 1 | 0 | 67% | 0,00 |" in russian
    assert "2,5 с" in russian  # noqa: RUF001
    assert "| Reliability | 3 scenario(s) played in trials, 1 flaky |" in text


def test_markdown_without_usage_or_trials_has_neither_section() -> None:
    text = to_markdown(_records(_result()))

    assert "Agent usage" not in text
    assert "Reliability" not in text
    assert "(trial" not in text


def test_console_shows_usage_and_the_reliability_table(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "400")

    render_console(_trial_records())

    out = capsys.readouterr().out
    assert "flaky (trial 2/3)" in out
    assert "agent usage 1,249 tokens (1,010 in / 239 out), 3 model request(s), $0.0123" in out
    assert "Reliability over trials (1 flaky)" in out
    assert re.search(r"flaky \(flaky\)\s+│\s+3\s+│\s+2\s+│\s+1\s+│\s+0\s+│\s+67%\s+│\s+0\.00", out)
    assert re.search(r"shaky\s+│\s+1\s+│\s+0\s+│\s+0\s+│\s+1\s+│\s+-\s+│\s+-", out)


def test_json_carries_usage_trials_and_reliability_through_the_round_trip() -> None:
    records = _trial_records()

    payload = json.loads(to_json(records))

    assert payload["usage"] == {
        "input_tokens": 1010,
        "output_tokens": 239,
        "total_tokens": 1249,
        "requests": 3,
        "cost": 0.0123,
    }
    assert payload["reliability"][0] == {
        "name": "flaky",
        "trials": 3,
        "passed": 2,
        "failed": 1,
        "warned": 0,
        "pass_rate": 0.6667,
        "pass_hat": 0.0,
        "flaky": True,
    }
    assert payload["reliability"][2]["pass_rate"] is None
    assert payload["reliability"][2]["pass_hat"] is None
    assert payload["scenarios"][0]["usage"]["cost"] == 0.0123
    assert (payload["scenarios"][2]["trial"], payload["scenarios"][2]["trials"]) == (2, 3)
    restored = deserialize_records(serialize_records(records))
    assert [(r.result.trial, r.result.trials, r.result.usage) for r in restored] == [
        (r.result.trial, r.result.trials, r.result.usage) for r in records
    ]


@pytest.mark.parametrize("with_gate", [False, True])
def test_comment_has_bounded_cases_and_excludes_private_evidence(
    monkeypatch: pytest.MonkeyPatch, with_gate: bool
) -> None:
    monkeypatch.setenv("CI_JOB_URL", "https://ci.example/job/123")
    secret = "PRIVATE_PAYLOAD"
    result = _result(success=False, reasoning=secret, failure_reason=secret, verdicts=[_verdict("failed", secret)])
    result.messages = [{"role": "user", "content": secret}]
    result.description = secret
    result.tool_calls = [secret]
    result.judge_calls = [replace(_judge_call(), additional_context=secret)]
    result.artifact_dir = f"/private/{secret}"
    records = [
        ScenarioRecord(
            replace(result, name=f"<case{i}>" + "x" * 800, attempt_id=f"attempt-{i}"), f"t.py::test_a[{secret}{i}]"
        )
        for i in range(80)
    ]
    text = to_comment(records, gate=evaluate(GatePolicy(), records) if with_gate else None)
    assert text.startswith(REPORT_MARKER)
    assert ("## Suite gate: FAIL" if with_gate else "## Simulation results") in text
    assert "Attempts: 0 PASS, 80 FAIL, 0 WARN." in text
    assert "75 additional cases" in text
    assert "CI job: https://ci.example/job/123" in text
    assert "attempt-0" in text and "&lt;case0&gt;" in text
    assert secret not in text and "<case0>" not in text
    assert text.count("(attempt ") == 5 and len(text) < 1800


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_comment_budget_uses_complete_attempt_links_or_identifiers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, locale: str
) -> None:
    job_url = "https://ci.example/job/123"
    monkeypatch.setenv("CI_JOB_URL", job_url)
    monkeypatch.setenv("CI_PROJECT_DIR", str(tmp_path))
    result = _result("🧪 <case> [link] @person " + "🚀" * 38, success=False)
    result.attempt_id = "run-01"
    records = _records(result)
    unlinked = to_comment(records, locale=locale)
    limit = len(unlinked.encode("utf-8"))
    result.artifact_dir = str(tmp_path / "attempts" / ("space (folder) " + "x" * 90))
    full = to_comment(records, locale=locale)

    assert len(full.encode("utf-8")) > limit > len(unlinked)
    assert "space%20%28folder%29%20" in full
    assert "&#91;link&#93; &#64;person" in unlinked
    assert job_url in unlinked
    assert "<code>run-01</code>" in unlinked
    assert to_comment(records, locale=locale, max_bytes=limit) == unlinked


def test_tight_comment_counts_all_omitted_cases() -> None:
    records = _records(*[_result(("🚀" * 80) + str(i), success=False) for i in range(7)])
    comment = to_comment(records, max_bytes=256)

    assert len(comment.encode("utf-8")) <= 256
    assert comment.startswith(REPORT_MARKER + "\n## Simulation results")
    assert "Attempts: 0 PASS, 7 FAIL, 0 WARN." in comment
    assert "7 additional cases in the full report" in comment
    assert "<code>" not in comment


def test_tight_comment_prioritizes_critical_cases_over_gate_threshold_details() -> None:
    result = _result("critical", success=False)
    result.attempt_id = "attempt-critical"
    records = _records(result)
    gate = evaluate(
        GatePolicy(scenario=[CaseRule(test_id="test_file.py::test_0", name=result.name, critical=True)]), records
    )

    comment = to_comment(records, gate=gate, max_bytes=256)

    assert len(comment.encode("utf-8")) <= 256
    assert "Suite gate: FAIL" in comment
    assert "Critical product failure" in comment
    assert "attempt-critical" in comment


def test_comment_has_more_headroom_in_gitlab_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    long_url = "https://ci.example/run/" + "x" * 60_000
    monkeypatch.setenv("CI_JOB_URL", long_url)
    monkeypatch.delenv("GITLAB_CI", raising=False)
    records = _records(_result("case"))

    assert long_url not in to_comment(records)
    monkeypatch.setenv("GITLAB_CI", "true")
    assert long_url in to_comment(records)
