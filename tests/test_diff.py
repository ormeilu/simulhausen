import json
from pathlib import Path
from typing import Any

import pytest

from simulhausen.cli import EXIT_OK, EXIT_REGRESSION, EXIT_USAGE, main
from simulhausen.diff import DIFF_MARKER, ScenarioSide, diff_reports, load_report
from simulhausen.evidence_export import EvidenceExportPolicy
from simulhausen.reporting import to_comment


def _scenario(name: str, status: str = "pass", *, test_id: str | None = "t.py::test", **extra: Any) -> dict[str, Any]:
    return {"name": name, "test_id": test_id, "status": status, "success": status == "pass", "turns": 2, **extra}


def _report(*scenarios: dict[str, Any]) -> dict[str, Any]:
    return {"scenarios": list(scenarios)}


def _kinds(diff: Any) -> dict[str, str]:
    return {delta.name: delta.kind for delta in diff.deltas}


def test_every_kind_of_change() -> None:
    base = _report(
        _scenario("stays green"),
        _scenario("breaks"),
        _scenario("gets fixed", "fail"),
        _scenario("goes away"),
        _scenario("loses its verdict"),
        _scenario("gets a verdict", "warn"),
        _scenario("still red", "fail"),
    )
    head = _report(
        _scenario("stays green"),
        _scenario("breaks", "fail", verdicts=[{"criterion": "asks for the order", "status": "failed"}]),
        _scenario("gets fixed"),
        _scenario("loses its verdict", "warn", failure_reason="harness failure: boom"),
        _scenario("gets a verdict"),
        _scenario("still red", "fail"),
        _scenario("brand new", "fail", failure_reason="assertion in script: nope"),
    )

    diff = diff_reports(base, head)

    assert _kinds(diff) == {
        "stays green": "unchanged",
        "breaks": "regressed",
        "gets fixed": "improved",
        "loses its verdict": "unverified",
        "gets a verdict": "verified",
        "still red": "unchanged",
        "brand new": "new",
        "goes away": "removed",
    }
    assert [delta.name for delta in diff.regressions] == ["breaks"]
    assert [delta.name for delta in diff.improvements] == ["gets fixed"]
    assert diff.has_regressions
    assert diff.base_pass_rate == pytest.approx(4 / 6)
    assert diff.head_pass_rate == pytest.approx(3 / 6)
    assert diff.summary() == (
        "pass rate 67% -> 50%; 1 newly failing, 1 fixed, 1 new, 1 removed, 1 unverified, 1 verified, 2 unchanged"
    )
    changes = {delta.name: delta.change for delta in diff.deltas}
    assert changes["breaks"] == "PASS → FAIL"
    assert changes["brand new"] == "new: FAIL"
    assert changes["goes away"] == "removed (was PASS)"
    assert changes["loses its verdict"] == "PASS → WARN"


def test_markdown_lists_regressions_with_what_failed() -> None:
    base = _report(_scenario("breaks", total_time=1.0, usage={"total_tokens": 100}), _scenario("gone"))
    head = _report(
        _scenario(
            "breaks",
            "fail",
            total_time=3.5,
            usage={"input_tokens": 200, "output_tokens": 50},
            failure_reason="assertion in script: a | b\nsecond line",
            verdicts=[
                {"criterion": "asks for the order", "status": "failed"},
                {"criterion": "is polite", "status": "passed"},
            ],
        ),
        _scenario("fresh"),
        _scenario("shaky", "warn"),
    )

    text = diff_reports(base, head).to_markdown()

    assert text.startswith(DIFF_MARKER)
    assert "pass rate 100% -> 50%; 1 newly failing" in text
    assert "### Newly failing (1)" in text
    assert "- **breaks**: PASS → FAIL" in text
    assert "  - failed criterion: asks for the order" in text
    assert "is polite" not in text
    assert "  - assertion in script: a \\| b second line" in text
    assert "### New (2)" in text
    assert "### Removed (1)" in text
    assert "Unknown provenance: scenario, criteria, judge, inputs" in text
    assert "| Pass rate | 100% | 50% | -50 pt |" in text
    assert "| Time | 1.0s | 3.5s | +2.5s |" in text
    assert "| Agent tokens | 100 | 250 | +150 |" in text
    assert "0 scenario(s) unchanged." in text


def test_a_clean_diff_has_no_token_row_without_usage() -> None:
    report = _report(_scenario("a"), _scenario("b", "warn"))

    diff = diff_reports(report, report)
    text = diff.to_markdown()

    assert not diff.has_regressions
    assert "1 unverified, 1 unchanged" in text
    assert "### Unverified (1)" in text
    assert "Agent tokens" not in text
    assert "1 scenario(s) unchanged." in text


def test_empty_reports() -> None:
    diff = diff_reports({}, {})

    assert diff.summary() == "pass rate - -> -; no scenarios"
    assert "| Pass rate | - | - | - |" in diff.to_markdown()
    assert diff.to_dict()["scenarios"] == []


def test_trials_are_compared_by_pass_rate_with_a_tolerance() -> None:
    def trials(passed: int, total: int = 5) -> list[dict[str, Any]]:
        return [_scenario("flaky", "pass" if index < passed else "fail") for index in range(total)]

    base, head = _report(*trials(4)), _report(*trials(3))

    assert _kinds(diff_reports(base, head)) == {"flaky": "regressed"}
    assert _kinds(diff_reports(base, head, tolerance=0.2)) == {"flaky": "unchanged"}
    assert _kinds(diff_reports(head, base, tolerance=0.1)) == {"flaky": "improved"}
    assert diff_reports(base, head).deltas[0].change == "4/5 passed → 3/5 passed"
    with pytest.raises(ValueError, match="tolerance must be"):
        diff_reports(base, head, tolerance=1.0)


def test_side_labels() -> None:
    side = ScenarioSide()
    for status in ("pass", "warn", "warn"):
        side.add(_scenario("s", status))
    assert side.label == "1/1 passed (+2 WARN)"
    assert side.pass_rate == 1.0

    unverified = ScenarioSide()
    unverified.add(_scenario("s", "warn"))
    unverified.add(_scenario("s", "warn"))
    assert unverified.label == "not verified"
    assert unverified.pass_rate is None


def test_scenarios_are_matched_by_test_and_name_and_old_reports_without_status_still_work() -> None:
    base = _report(
        {"name": "same name", "test_id": "a.py::one", "success": True},
        {"name": "same name", "test_id": "b.py::two", "success": True},
        {"name": "no test", "success": False},
    )
    head = _report(
        {"name": "same name", "test_id": "a.py::one", "success": False},
        {"name": "same name", "test_id": "b.py::two", "success": True},
        {"name": "no test", "success": False},
    )

    diff = diff_reports(base, head)

    assert [(delta.test_id, delta.kind) for delta in diff.deltas] == [
        ("a.py::one", "regressed"),
        ("b.py::two", "unchanged"),
        (None, "unchanged"),
    ]


def test_to_dict_is_json_ready() -> None:
    base = _report(_scenario("a", usage={"total_tokens": 5}))
    head = _report(_scenario("a", "fail", failure_reason="x"), _scenario("b", usage={"total_tokens": 7}))

    data = json.loads(json.dumps(diff_reports(base, head, tolerance=0.1).to_dict()))

    assert data["tolerance"] == 0.1
    assert data["counts"]["regressed"] == 1
    assert data["base"]["usage"]["total_tokens"] == 5
    assert data["head"]["usage"]["total_tokens"] == 7
    first, second = data["scenarios"]
    assert first["kind"] == "regressed"
    assert first["head"]["failure_reason"] == "x"
    assert first["head"]["usage"] is None
    assert second["base"] is None
    assert second["head"]["usage"]["total_tokens"] == 7


def _call(participant: str, milliseconds: int, outcome: str = "reply") -> dict[str, Any]:
    return {"participant": participant, "elapsed_ns": milliseconds * 1_000_000, "outcome": outcome}


def test_target_latency_compares_completed_replies_per_case_and_participant() -> None:
    base = _report(
        _scenario("same name", target_calls=[_call("agent", 100), _call("agent", 1, "error"), _call("billing", 200)]),
        _scenario(
            "same name", target_calls=[_call("agent", 200), _call("support", 1, "error"), _call("[omitted]", 20)]
        ),
        _scenario("same name", test_id="legacy.py::test", total_time=900),
    )
    head = _report(
        _scenario("same name", target_calls=[_call("agent", 300), _call("billing", 100), _call("support", 250)]),
        _scenario("same name", target_calls=[_call("agent", 500), {**_call("agent", 0), "elapsed_ns": False}]),
        _scenario("same name", test_id="legacy.py::test", total_time=1),
        _scenario("new case", target_calls=[_call("agent", 2000)]),
    )

    comparison = diff_reports(base, head)
    measured, legacy, added = comparison.to_dict()["scenarios"]
    agent, billing, support = measured["target_latency"]
    assert measured["kind"] == "unchanged"
    assert agent == {
        "participant": "agent",
        "base": {"replies": 2, "median_ns": 150_000_000},
        "head": {"replies": 2, "median_ns": 400_000_000},
        "delta_ns": 250_000_000,
        "delta_percent": pytest.approx(166.6666666667),
    }
    assert billing["delta_ns"] == -100_000_000 and billing["delta_percent"] == -50.0
    assert support["base"] == {"replies": 0, "median_ns": None}
    assert support["delta_ns"] is None and support["delta_percent"] is None
    assert legacy["target_latency"] == added["target_latency"] == []
    assert not comparison.has_regressions
    for output in (comparison.to_text(), comparison.to_markdown(), comparison.to_comment()):
        assert "150.000 ms (n=2) → 400.000 ms (n=2) (+250.000 ms, +166.7%) · slower" in output
        assert "· faster" in output
        assert "no completed replies → 250.000 ms (n=1)" in output
        assert "2,000.000 ms" not in output
    assert "same name: unmeasured" in comparison.to_text()
    assert "Медианное время ответа агента" in comparison.to_markdown(locale="ru")
    assert "150,000 мс (n = 2) → 400,000 мс (n = 2)" in comparison.to_comment(locale="ru")
    assert "· медленнее" in comparison.to_comment(locale="ru")
    assert "· быстрее" in comparison.to_comment(locale="ru")


def test_repeated_and_shared_target_measurements_do_not_inflate_latency_comparison() -> None:
    def attempt(name: str, measurement: str, millis: int) -> dict[str, Any]:
        return _scenario(name, target_measurement_id=measurement, target_calls=[_call("agent", millis)])

    reused = attempt("with regrade", "shared", 900)
    past = attempt("with regrade", "old", 100)
    latest = attempt("with regrade", "fresh", 200)
    omitted = attempt("with regrade", "[omitted]", 901)
    same = attempt("same transcript on both sides", "same", 3)
    comparison = diff_reports(_report(reused, past, past, same), _report(reused, latest, latest, same, omitted))

    measured, unmeasured = comparison.to_dict()["scenarios"]
    assert measured["shared_target_measurements"] == 1
    [agent] = measured["target_latency"]
    assert agent["base"] == {"replies": 1, "median_ns": 100_000_000}
    assert agent["head"] == {"replies": 1, "median_ns": 200_000_000}
    assert unmeasured["target_latency"] == [] and unmeasured["shared_target_measurements"] == 1
    assert "same transcript on both sides: unmeasured (Shared measurements excluded: 1)" in comparison.to_text()
    assert "900.000 ms" not in comparison.to_markdown()


def test_target_latency_with_a_legacy_baseline_and_anonymous_comment() -> None:
    before = _report(_scenario("Private case", total_time=1000))
    after = _report(_scenario("Private case", target_calls=[_call("Private target", 120)]))
    comparison = diff_reports(before, after)

    [scenario] = comparison.to_dict()["scenarios"]
    [target] = scenario["target_latency"]
    assert target["base"] is None and target["delta_ns"] is None
    assert "Reply latency was not measured." in diff_reports(before, before).to_comment()
    note = to_comment([], comparison=comparison, export_policy=EvidenceExportPolicy(omit_fields=("secret",)))
    assert "Median reply latency: Case 1 / Target 1: unmeasured → 120.000 ms (n=1)" in note
    assert "Private" not in note


def test_comment_prioritizes_latency_when_comparison_detail_does_not_all_fit() -> None:
    name = "🧪" * 80
    before = _report(_scenario(name, target_calls=[_call("agent", 10)]))
    after = _report(_scenario(name, "fail", target_calls=[_call("agent", 20)]))
    comparison = diff_reports(before, after)

    note = comparison.to_comment(max_bytes=540)
    assert len(note.encode()) <= 540
    assert "1 newly failing" in note
    assert "10.000 ms (n=1) → 20.000 ms (n=1) (+10.000 ms, +100.0%)" in note


def test_replayed_timings_do_not_count_or_suppress_the_fresh_measurement() -> None:
    old = _scenario("case", target_measurement_id="old", target_calls=[_call("agent", 10)])
    fresh = _scenario("case", target_measurement_id="fresh", target_calls=[_call("agent", 20)])
    old_replay, fresh_replay = (dict(attempt, target_calls_replayed=True) for attempt in (old, fresh))
    diff = diff_reports(_report(old, fresh_replay), _report(old_replay, fresh_replay, fresh))

    [case] = diff.to_dict()["scenarios"]
    [agent] = case["target_latency"]
    assert case["shared_target_measurements"] == 0
    assert agent["base"] == {"replies": 1, "median_ns": 10_000_000}
    assert agent["head"] == {"replies": 1, "median_ns": 20_000_000}
    assert "10.000 ms (n=1) → unmeasured" in diff_reports(_report(old), _report(fresh_replay)).to_text()


# -- files and the command line -------------------------------------------------------


def _write(path: Path, report: Any) -> Path:
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def test_load_report_rejects_what_is_not_a_report(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cannot read the report"):
        load_report(tmp_path / "missing.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read the report"):
        load_report(broken)
    with pytest.raises(ValueError, match="is not a simulhausen JSON report"):
        load_report(_write(tmp_path / "list.json", [1]))
    with pytest.raises(ValueError, match="is not a simulhausen JSON report"):
        load_report(_write(tmp_path / "other.json", {"scenarios": "no"}))
    assert load_report(_write(tmp_path / "ok.json", _report())) == {"scenarios": []}


def test_cli_writes_the_comparison_and_reports_regressions(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = _write(tmp_path / "base.json", _report(_scenario("a"), _scenario("b")))
    head = _write(tmp_path / "head.json", _report(_scenario("a", "fail"), _scenario("b")))
    md, data = tmp_path / "out" / "diff.md", tmp_path / "out" / "diff.json"

    code = main(["report", "diff", str(base), str(head), "--md", str(md), "--json", str(data)])

    assert code == EXIT_OK
    out = capsys.readouterr().out
    assert "pass rate 100% -> 50%; 1 newly failing, 1 unchanged" in out
    assert "Newly failing: a: PASS → FAIL. Unknown provenance: scenario, criteria, judge, inputs." in out
    assert md.read_text(encoding="utf-8").startswith(DIFF_MARKER)
    assert json.loads(data.read_text(encoding="utf-8"))["counts"]["regressed"] == 1

    assert main(["report", "diff", str(base), str(head), "--fail-on-regression"]) == EXIT_REGRESSION
    assert main(["report", "diff", str(base), str(base), "--fail-on-regression"]) == EXIT_OK


def test_cli_locale_translates_human_comparisons_and_keeps_machine_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _write(tmp_path / "base.json", _report(_scenario("Scenario", total_time=1.5, usage={"total_tokens": 1234})))
    head = _write(
        tmp_path / "head.json",
        _report(
            _scenario(
                "Scenario",
                "fail",
                verdicts=[{"criterion": "Ask for the order", "status": "failed"}],
                total_time=3,
                usage={"total_tokens": 2456},
            )
        ),
    )
    markdown, comment = tmp_path / "full.md", tmp_path / "comment.md"
    machine_en, machine_ru = tmp_path / "en.json", tmp_path / "ru.json"
    cli = ["report", "diff", str(base), str(head), "--fail-on-regression"]
    assert main([*cli, "--json", str(machine_en)]) == EXIT_REGRESSION
    assert "pass rate 100% -> 0%" in capsys.readouterr().out

    assert (
        main([*cli, "--locale", "ru", "--md", str(markdown), "--comment", str(comment), "--json", str(machine_ru)])
        == EXIT_REGRESSION
    )

    terminal = capsys.readouterr().out
    assert "доля успешных 100% -> 0%; начали падать: 1" in terminal
    assert "Начали падать: Scenario: PASS → FAIL." in terminal
    assert "Неизвестны условия проверки: сценарий, критерии, судья, входные данные." in terminal
    full = markdown.read_text(encoding="utf-8")
    assert "критерий не соблюдён: Ask for the order" in full
    assert "| Токены агента | 1\u202f234 | 2\u202f456 | +1\u202f222 |" in full
    assert "| Время | 1,5 с | 3,0 с | +1,5 с |" in full  # noqa: RUF001
    note = comment.read_text(encoding="utf-8")
    assert "### Сравнение с базовым запуском" in note  # noqa: RUF001
    assert "Ask for the order" not in note
    assert machine_en.read_bytes() == machine_ru.read_bytes()


def test_cli_reports_a_bad_file_as_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = _write(tmp_path / "base.json", _report())

    assert main(["report", "diff", str(base), str(tmp_path / "missing.json")]) == EXIT_USAGE
    assert "cannot read the report" in capsys.readouterr().err
    assert main(["report", "diff", str(base), str(base), "--tolerance", "2"]) == EXIT_USAGE
    assert "tolerance must be" in capsys.readouterr().err


def test_russian_diff_preserves_custom_metadata_that_matches_catalog_keys() -> None:
    comparison = diff_reports(_report(_scenario("a")), _report(_scenario("a", "fail")))
    comparison.head_gate = "fail"
    comparison.head_gate_reasons = ("Summary",)
    [delta] = comparison.deltas
    delta.head_gate = "fail"
    delta.gate_reason = "Scenario"
    delta.basis = {"Summary": "unknown"}

    text = comparison.to_markdown(locale="ru")
    assert "\nSummary\n" in text
    assert "(проверка набора: FAIL, Scenario)" in text
    assert "Неизвестны условия проверки: Summary." in text


_PROVENANCE = dict.fromkeys(
    ("scenario", "criteria", "criteria_providers", "criteria_versions", "judge", "input_config", "inputs"), "original"
)


@pytest.mark.parametrize(
    ("component", "dimension"),
    [
        ("scenario", "scenario"),
        ("criteria", "criteria"),
        ("criteria_providers", "criteria"),
        ("criteria_versions", "criteria"),
        ("judge", "judge"),
        ("input_config", "inputs"),
        ("inputs", "inputs"),
    ],
)
def test_changed_basis_is_visible_but_does_not_trigger_exit_3(
    component: str, dimension: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _write(tmp_path / "base.json", _report(_scenario("a", provenance=_PROVENANCE)))
    head = _write(tmp_path / "head.json", _report(_scenario("a", "fail", provenance=_PROVENANCE | {component: "new"})))
    diff = diff_reports(load_report(base), load_report(head))
    assert diff.to_dict()["counts"]["regressed"] == 1
    assert diff.deltas[0].basis == dict.fromkeys(("scenario", "criteria", "judge", "inputs"), "same") | {
        dimension: "changed"
    }
    assert not diff.has_regressions
    assert main(["report", "diff", str(base), str(head), "--fail-on-regression"]) == EXIT_OK
    assert f"Newly failing: a: PASS → FAIL. Changed: {dimension}." in capsys.readouterr().out


def test_trial_input_mix_changes_basis_but_repeating_the_same_mix_preserves_it() -> None:
    def report(inputs: str, status: str) -> dict[str, Any]:
        return _report(*[_scenario("a", status, provenance=_PROVENANCE | {"inputs": value}) for value in inputs])

    base = report("xxy", "pass")
    repeated = diff_reports(base, report("xxxxyy", "fail"))
    changed = diff_reports(base, report("xyy", "fail"))

    assert repeated.deltas[0].basis["inputs"] == "same"
    assert repeated.has_regressions
    assert changed.deltas[0].basis["inputs"] == "changed"
    assert not changed.has_regressions


def _published(release: str, *, missing: bool = False) -> dict[str, Any]:
    reports = []
    cases = []
    decisions = []
    for source, status in (
        ("git", "pass" if release == "older" else "fail"),
        ("admin", "fail" if release == "older" else "pass"),
        ("missing", "unverified" if missing else "pass"),
    ):
        nodeid = f"suite-{release}::refund[{source}]"
        cases.append(
            {
                "scenario": source,
                "scenario_id": "refund",
                "test_id": nodeid,
                "name": f"case from {release}",
                "scenario_sha256": release if source == "git" else "unchanged declaration",
            }
        )
        decisions.append({"test_id": nodeid, "name": f"case from {release}", "status": status, "critical": True})
        if status != "unverified":
            reports.append(_scenario(f"case from {release}", status, test_id=nodeid, attempt_id=f"attempt-{source}"))
    return {
        "scenarios": reports,
        "published_suite": {"cases": cases, "release": release},
        "gate": {"status": "fail", "cases": decisions},
    }


def test_published_releases_match_source_across_new_test_ids_and_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    older, newer = _published("older"), _published("newer", missing=True)
    diff = diff_reports(older, newer)

    assert [(case.source_id, case.outcome) for case in diff.deltas] == [
        ("git", "Newly failing"),
        ("admin", "Fixed"),
        ("missing", "Gate decision changed"),
    ]
    assert [case.basis["scenario"] for case in diff.deltas] == ["changed", "same", "same"]
    assert diff.of_kind("new", "removed") == []
    assert diff.of_kind("unverified")[0].source_id == "missing"
    assert not diff.has_regressions
    comment = diff.to_comment()
    assert "Suite gate: FAIL → FAIL" in comment
    assert "Critical case unverified" in comment
    assert "Newly failing: <code>refund</code> / <code>git</code>" in comment
    assert "Fixed: <code>refund</code> / <code>admin</code>" in comment
    assert "attempt-git" in comment
    assert "suite-newer" not in comment
    assert "**case from newer (git)**" in diff.to_markdown()
    base = _write(tmp_path / "base.json", older)
    head = _write(tmp_path / "head.json", newer)
    assert main(["report", "diff", str(base), str(head)]) == EXIT_OK
    assert "Newly failing: case from newer (git)" in capsys.readouterr().out


def test_gate_outcome_can_change_without_a_decline_in_trial_pass_rate() -> None:
    base = _report(_scenario("a", "fail"), _scenario("a"))
    head = _report(_scenario("a", "fail"), _scenario("a"))
    base["gate"] = {"status": "pass", "cases": [{"test_id": "t.py::test", "name": "a", "status": "pass"}]}
    head["gate"] = {"status": "fail", "cases": [{"test_id": "t.py::test", "name": "a", "status": "fail"}]}

    diff = diff_reports(base, head)

    assert diff.deltas[0].kind == "unchanged"
    assert diff.deltas[0].outcome == "Newly failing"
    assert "1/2 passed → 1/2 passed (gate PASS → FAIL)" in diff.to_comment()
    assert not diff.has_regressions


def test_note_points_to_the_attempt_that_lost_verification() -> None:
    base = _report(_scenario("a"))
    head = _report(_scenario("a", attempt_id="passed"), _scenario("a", "warn", attempt_id="unverified"))
    base["gate"] = {"status": "pass", "cases": [{"test_id": "t.py::test", "name": "a", "status": "pass"}]}
    head["gate"] = {"status": "fail", "cases": [{"test_id": "t.py::test", "name": "a", "status": "unverified"}]}

    note = diff_reports(base, head).to_comment()

    assert "gate PASS → UNVERIFIED" in note
    assert "attempt <code>unverified</code>" in note


def test_cli_note_is_bounded_and_excludes_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI_JOB_URL", "https://gitlab.example/jobs/42")
    base = _write(tmp_path / "base.json", _report(*[_scenario(f"<case {i}>") for i in range(7)]))
    head = _write(
        tmp_path / "head.json",
        _report(
            *[
                _scenario(
                    f"<case {i}>",
                    "fail",
                    failure_reason="ERRORDATA",
                    messages=[{"role": "user", "content": "MESSAGEDATA"}],
                    verdicts=[{"criterion": "RUBRICDATA", "status": "failed"}],
                    judge_calls=[{"additional_context": "CONTEXTDATA"}],
                    artifact_dir="PATHDATA",
                    attempt_id=f"attempt-{i}",
                )
                for i in range(7)
            ]
        ),
    )
    for path in (base, head):
        data = load_report(path)
        for scenario in data["scenarios"]:
            scenario["test_id"] += "[PARAMDATA]"
        _write(path, data)
    md, comment = tmp_path / "full.md", tmp_path / "comment.md"

    assert main(["report", "diff", str(base), str(head), "--md", str(md), "--comment", str(comment)]) == EXIT_OK

    text = comment.read_text()
    assert text.startswith(DIFF_MARKER)
    assert "7 newly failing" in text
    assert text.count("\n- Newly failing") == 7
    assert "additional cases" not in text
    assert "attempt-6" in text
    assert "<code>&lt;case 0&gt;</code>" in text
    assert "[Open CI job](<https://gitlab.example/jobs/42>)" in text
    assert "attempt-0" in text
    assert "DATA" not in text
    assert "ERRORDATA" in md.read_text()


def test_cli_note_configures_utf8_limit_without_changing_full_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = [f"🧪 {i} " + "🚀" * 80 for i in range(7)]
    base = _write(tmp_path / "base.json", _report(*[_scenario(name) for name in names]))
    head_report = _report(*[_scenario(name, "fail", failure_reason="PRIVATE_EVIDENCE") for name in names])
    head_report["gate"] = {"status": "fail"}
    head = _write(tmp_path / "head.json", head_report)
    markdown, comment = tmp_path / "full.md", tmp_path / "comment.md"
    command = ["report", "diff", str(base), str(head), "--locale", "ru"]
    command += ["--md", str(markdown), "--comment", str(comment)]

    assert main([*command, "--comment-max-bytes", "512", "--fail-on-regression"]) == EXIT_REGRESSION
    raw = comment.read_bytes()
    text = raw.decode("utf-8")
    assert len(raw) <= 512
    assert text.startswith(DIFF_MARKER + "\nПроверка набора: FAIL")  # noqa: RUF001
    assert "начали падать: 7" in text
    assert "Другие сценарии в полном сравнении: 7" in text
    assert "PRIVATE_EVIDENCE" not in text
    assert "PRIVATE_EVIDENCE" in markdown.read_text(encoding="utf-8")
    assert main([*command, "--comment-max-bytes", "255"]) == EXIT_USAGE
    assert "не меньше 256" in capsys.readouterr().err
    assert comment.read_bytes() == raw
