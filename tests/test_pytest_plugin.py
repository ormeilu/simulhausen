import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

import simulhausen as sim
from simulhausen import JudgeCall, ScenarioResult, collector
from simulhausen.pytest_plugin import (
    pytest_runtest_protocol,
    pytest_sessionfinish,
    pytest_simulation_summary,
    pytest_testnodedown,
)
from simulhausen.reporting import REPORT_MARKER, ScenarioRecord, serialize_records

SCENARIOS = """
import pytest
import simulhausen as sim


def agent_under_test():
    return sim.function_adapter(lambda agent_input: "pong")


@pytest.mark.simulation
@pytest.mark.asyncio
async def test_good_scenario():
    result = await sim.run(
        "good scenario", "pings the agent", [agent_under_test()], [sim.user("ping"), sim.agent(), sim.succeed("pong")]
    )
    assert result.success


@pytest.mark.simulation
@pytest.mark.asyncio
async def test_bad_scenario():
    result = await sim.run(
        "bad scenario", "pings the agent", [agent_under_test()], [sim.user("ping"), sim.agent(), sim.fail("no pong")]
    )
    assert result.success, result.failure_summary()
"""

PLAIN_TEST = "def test_plain():\n    assert True\n"

INI = "[pytest]\nasyncio_mode = auto\nasyncio_default_fixture_loop_scope = function\n"


@pytest.fixture
def project(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    monkeypatch.setenv("COLUMNS", "250")
    pytester.makeini(INI)
    pytester.makepyfile(test_scenarios=SCENARIOS)
    return pytester


# -- end to end, in a subprocess ----------------------------------------------


def test_reports_and_terminal_summary(project: pytest.Pytester) -> None:
    result = project.runpytest_subprocess("--sim-report=out/nested/sim.json", "--sim-report-md=out/sim.md")

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(passed=1, failed=1)

    out = result.stdout.str()
    summary = out.split("1 passed in ")[-1]
    assert "Attempts: 1 PASS, 1 FAIL, 0 WARN." in summary
    assert "Rerun: pytest test_scenarios.py::test_bad_scenario" in summary
    assert "Report: out/sim.md" in summary
    assert "good scenario" not in summary
    assert "fail(): no pong" in summary
    assert summary.endswith("Simulations: FAIL · exit 1")

    payload = json.loads((project.path / "out/nested/sim.json").read_text(encoding="utf-8"))
    assert (payload["total"], payload["passed"], payload["failed"], payload["warned"]) == (2, 1, 1, 0)
    scenarios = {s["name"]: s for s in payload["scenarios"]}
    assert scenarios["good scenario"]["status"] == "pass"
    assert scenarios["bad scenario"]["failure_reason"] == "fail(): no pong"
    assert scenarios["bad scenario"]["test_id"] == "test_scenarios.py::test_bad_scenario"
    assert scenarios["good scenario"]["messages"] == [
        {"role": "user", "content": "ping"},
        {"role": "assistant", "content": "pong"},
    ]

    markdown = (project.path / "out/sim.md").read_text(encoding="utf-8")
    assert markdown.startswith(REPORT_MARKER)
    assert "PASS 1 / FAIL 1" in markdown
    assert "<b>bad scenario</b>" in markdown


def test_report_preserves_independent_check_outcomes(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)
    pytester.makepyfile(
        test_checks="""
        import pytest
        import simulhausen as sim

        def wrong_reply(state):
            assert state.last_agent_message_str() == "denied", "expected the request to be denied"

        async def actual_reply(state):
            assert state.last_agent_message_str() == "approved"

        def no_duplicate_charge(state):
            assert not state.has_tool_call("charge_twice")
            if not state.has_complete_tool_visibility(requests=False):
                raise sim.MissingEvidence("charge tool execution is not observable")

        def broken_probe(state):
            raise sim.SimulationHarnessError("ledger probe timed out")

        @pytest.mark.simulation
        @pytest.mark.parametrize("name,checks", [
            ("independent", [sim.check("Denies the request", wrong_reply),
                             sim.check("Returns the observed reply", actual_reply)]),
            ("missing", [sim.check("Avoids duplicate charges", no_duplicate_charge),
                         sim.check("Returns the observed reply", actual_reply)]),
            ("harness", [sim.check("Returns the observed reply", actual_reply),
                          sim.check("Reads the ledger", broken_probe),
                          sim.check("Checks the rule", wrong_reply)]),
            ("blocking", [wrong_reply, sim.check("Returns the observed reply", actual_reply)]),
        ])
        async def test_scenario(name, checks):
            result = await sim.run(
                name, "Exercise check behavior", [sim.function_adapter(lambda _: "approved")],
                [sim.user("May I proceed?"), sim.agent(), *checks],
            )
            assert result.success, result.failure_summary()
        """,
    )

    run = pytester.runpytest_subprocess("--sim-report=checks.json")

    assert run.ret == pytest.ExitCode.TESTS_FAILED
    run.assert_outcomes(failed=4)
    payload = json.loads((pytester.path / "checks.json").read_text(encoding="utf-8"))
    assert (payload["failed"], payload["warned"]) == (2, 2)
    scenarios = {record["name"]: record for record in payload["scenarios"]}
    assert {
        name: (record["status"], record["harness_error"], [(v["criterion"], v["status"]) for v in record["verdicts"]])
        for name, record in scenarios.items()
    } == {
        "independent": ("fail", False, [("Denies the request", "failed"), ("Returns the observed reply", "passed")]),
        "missing": (
            "warn",
            False,
            [("Avoids duplicate charges", "inconclusive"), ("Returns the observed reply", "passed")],
        ),
        "harness": ("warn", True, [("Returns the observed reply", "passed")]),
        "blocking": ("fail", False, []),
    }
    assert "expected the request to be denied" in scenarios["independent"]["verdicts"][0]["reasoning"]
    assert scenarios["missing"]["verdicts"][0]["reasoning"] == "charge tool execution is not observable"
    assert scenarios["independent"]["failure_reason"] is None
    assert scenarios["missing"]["failure_reason"] is None
    assert "ledger probe timed out" in scenarios["harness"]["failure_reason"]
    assert scenarios["blocking"]["failure_reason"].startswith("assertion in script: expected the request to be denied")


def test_benchmark_mode_turns_failures_into_exit_code_zero(project: pytest.Pytester) -> None:
    result = project.runpytest_subprocess("--sim-benchmark", "--sim-report=sim.json")

    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1, failed=1)
    assert "Attempts: 1 PASS, 1 FAIL, 0 WARN." in result.stdout.str()
    assert result.stdout.str().endswith("Benchmark (non-blocking) · exit 0")
    assert json.loads((project.path / "sim.json").read_text(encoding="utf-8"))["failed"] == 1


def test_benchmark_preserves_mixed_suite_failure(project: pytest.Pytester) -> None:
    project.makepyfile(test_unit="def test_unit(): assert False")
    result = project.runpytest_subprocess("--sim-benchmark", "--sim-report=out.json")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(passed=1, failed=2)
    assert result.stdout.str().endswith("Benchmark (non-blocking) · exit 1")
    assert json.loads((project.path / "out.json").read_text())["failed"] == 1


def test_benchmark_mode_keeps_other_exit_codes(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)

    assert pytester.runpytest_subprocess("--sim-benchmark").ret == pytest.ExitCode.NO_TESTS_COLLECTED

    pytester.makepyfile(test_syntax="def oops(:\n")
    assert pytester.runpytest_subprocess("--sim-benchmark").ret == pytest.ExitCode.INTERRUPTED


def test_plain_tests_leave_no_report_and_no_summary(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)
    pytester.makepyfile(test_plain=PLAIN_TEST)

    result = pytester.runpytest_subprocess("--sim-report=sim.json", "--sim-report-md=sim.md")

    result.assert_outcomes(passed=1)
    assert "Simulations:" not in result.stdout.str()
    assert not (pytester.path / "sim.json").exists()
    assert not (pytester.path / "sim.md").exists()


def test_debug_without_dash_s_is_a_usage_error(project: pytest.Pytester) -> None:
    result = project.runpytest_subprocess("--sim-debug")

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert "--sim-debug reads your messages from stdin: run it with -s" in result.stderr.str()
    assert "passed" not in result.stdout.str()


def test_debug_with_dash_s_switches_the_config_on(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        test_debug=("import simulhausen as sim\n\ndef test_debug_flag():\n    assert sim.get_config().debug is True\n"),
        test_nodebug=(
            "import simulhausen as sim\n\ndef test_debug_flag():\n    assert sim.get_config().debug is False\n"
        ),
    )

    assert pytester.runpytest_subprocess("--sim-debug", "-s", "test_debug.py").ret == pytest.ExitCode.OK
    assert pytester.runpytest_subprocess("test_nodebug.py").ret == pytest.ExitCode.OK


def test_the_simulation_marker_is_registered(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)
    pytester.makepyfile(test_marked="import pytest\n\n@pytest.mark.simulation\ndef test_marked():\n    pass\n")

    markers = pytester.runpytest_subprocess("--markers")
    strict = pytester.runpytest_subprocess("--strict-markers")

    markers.stdout.fnmatch_lines(["@pytest.mark.simulation: scenario simulation test that calls real LLMs"])
    strict.assert_outcomes(passed=1)


def test_options_are_listed_in_help(pytester: pytest.Pytester) -> None:
    result = pytester.runpytest_subprocess("--help")

    result.stdout.fnmatch_lines(
        [
            "*scenario simulations (simulhausen):*",
            "*--sim-benchmark*",
            "*--sim-report-comment-max-bytes=BYTES*",
            "*--sim-locale={en,ru}*",
            "*--sim-report=PATH*",
            "*--sim-report-evidence*",
            "*--sim-report-md=PATH*",
            "*--sim-trials=N*",
            "*--sim-debug*",
        ]
    )


# -- hooks, in process --------------------------------------------------------


def _result(name: str, *, success: bool = True) -> ScenarioResult:
    return ScenarioResult(name=name, description="", success=success, turns=1)


def _judged(name: str) -> ScenarioResult:
    return ScenarioResult(
        name=name, description="", success=True, turns=1, judge_calls=[JudgeCall(criteria=["polite"])]
    )


def _config(pytester: pytest.Pytester, *args: str) -> pytest.Config:
    pytester.makeini(INI)
    return pytester.parseconfig(*args)


def _session(config: pytest.Config, exitstatus: int = pytest.ExitCode.OK) -> pytest.Session:
    return cast(pytest.Session, SimpleNamespace(config=config, exitstatus=exitstatus))


def _as_xdist_worker(config: pytest.Config) -> dict[str, Any]:
    """Mark the config the way pytest-xdist does on a worker; returns its ``workeroutput``."""
    output: dict[str, Any] = {}
    vars(config).update(workerinput={}, workeroutput=output)
    return output


def _fill(*items: tuple[str | None, ScenarioResult]) -> None:
    for test_id, result in items:
        collector.set_current_test(test_id)
        collector.add(result)
    collector.set_current_test(None)


def test_session_finish_writes_reports_in_a_stable_order(pytester: pytest.Pytester) -> None:
    config = _config(pytester, "--sim-report=deep/er/sim.json", "--sim-report-md=sim.md")
    _fill(
        ("t.py::test_b", _result("b")),
        ("t.py::test_a", _result("z")),
        ("t.py::test_a", _result("a")),
        (None, _result("orphan")),
    )

    pytest_sessionfinish(_session(config), 0)

    payload = json.loads((pytester.path / "deep/er/sim.json").read_text(encoding="utf-8"))
    assert [(s["test_id"], s["name"]) for s in payload["scenarios"]] == [
        (None, "orphan"),
        ("t.py::test_a", "a"),
        ("t.py::test_a", "z"),
        ("t.py::test_b", "b"),
    ]
    assert (pytester.path / "sim.md").read_text(encoding="utf-8").startswith(REPORT_MARKER)


@pytest.mark.parametrize("evidence", [False, True])
def test_session_finish_writes_judge_evidence_only_when_asked(pytester: pytest.Pytester, evidence: bool) -> None:
    config = _config(pytester, "--sim-report=sim.json", *(["--sim-report-evidence"] if evidence else []))
    _fill(("t.py::test_a", _judged("a")))

    pytest_sessionfinish(_session(config), 0)

    [scenario] = json.loads((pytester.path / "sim.json").read_text(encoding="utf-8"))["scenarios"]
    assert ("judge_calls" in scenario) is evidence
    if evidence:
        assert scenario["judge_calls"][0]["criteria"] == ["polite"]


@pytest.mark.parametrize("evidence", [False, True])
def test_xdist_worker_ships_judge_evidence_only_when_asked(pytester: pytest.Pytester, evidence: bool) -> None:
    config = _config(pytester, *(["--sim-report-evidence"] if evidence else []))
    output = _as_xdist_worker(config)
    _fill(("t.py::test_a", _judged("a")))

    pytest_sessionfinish(_session(config), 0)

    [shipped] = output["simulhausen_records"]
    assert ("judge_calls" in shipped) is evidence


def test_session_finish_without_results_writes_nothing(pytester: pytest.Pytester) -> None:
    config = _config(pytester, "--sim-report=sim.json", "--sim-report-md=sim.md")

    pytest_sessionfinish(_session(config), 0)

    assert not (pytester.path / "sim.json").exists()
    assert not (pytester.path / "sim.md").exists()


@pytest.mark.parametrize(
    ("benchmark", "exitstatus", "expected"),
    [
        (True, pytest.ExitCode.TESTS_FAILED, pytest.ExitCode.TESTS_FAILED),
        (True, pytest.ExitCode.INTERNAL_ERROR, pytest.ExitCode.INTERNAL_ERROR),
        (True, pytest.ExitCode.NO_TESTS_COLLECTED, pytest.ExitCode.NO_TESTS_COLLECTED),
        (False, pytest.ExitCode.TESTS_FAILED, pytest.ExitCode.TESTS_FAILED),
    ],
)
def test_session_finish_preserves_exit_without_recorded_scenario_failure(
    pytester: pytest.Pytester, benchmark: bool, exitstatus: pytest.ExitCode, expected: pytest.ExitCode
) -> None:
    config = _config(pytester, *(["--sim-benchmark"] if benchmark else []))
    session = _session(config, exitstatus)

    pytest_sessionfinish(session, exitstatus)

    assert session.exitstatus == expected


def test_xdist_worker_ships_its_records_instead_of_writing_reports(pytester: pytest.Pytester) -> None:
    config = _config(pytester, "--sim-report=sim.json")
    output = _as_xdist_worker(config)
    _fill(("t.py::test_b", _result("b")), ("t.py::test_a", _result("a", success=False)))

    pytest_sessionfinish(_session(config), 1)

    shipped = output["simulhausen_records"]
    assert [item["name"] for item in shipped] == ["a", "b"]
    assert not (pytester.path / "sim.json").exists()


def test_xdist_controller_merges_worker_records() -> None:
    worker_records = [ScenarioRecord(result=_result("remote", success=False), test_id="t.py::test_remote")]
    node = SimpleNamespace(workeroutput={"simulhausen_records": serialize_records(worker_records)})

    pytest_testnodedown(node, None)

    assert collector.records == worker_records


@pytest.mark.parametrize(
    "node",
    [SimpleNamespace(), SimpleNamespace(workeroutput={}), SimpleNamespace(workeroutput={"simulhausen_records": []})],
)
def test_xdist_controller_ignores_workers_without_records(node: SimpleNamespace) -> None:
    pytest_testnodedown(node, None)

    assert collector.records == []


def test_verbose_terminal_summary_includes_dialogue(project: pytest.Pytester) -> None:
    result = project.runpytest_subprocess("-v", "test_scenarios.py::test_good_scenario")
    result.assert_outcomes(passed=1)
    out = result.stdout.str()
    assert "good scenario" in out and "ping" in out and "pong" in out
    assert out.endswith("Simulations: PASS · exit 0 · Attempts passed: 1")


@pytest.mark.parametrize("args", [("--no-summary",), ("-p", "no:terminal")])
def test_disabled_terminal_summary_preserves_gate(project: pytest.Pytester, args: tuple[str, ...]) -> None:
    _policy_suite(project)
    project.makefile(".toml", strict="fail_below = 1")
    result = project.runpytest_subprocess(*args, "--sim-gate=strict.toml", "--sim-report=r.json")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert "Suite gate" not in result.stdout.str()
    assert json.loads((project.path / "r.json").read_text())["gate"]["status"] == "fail"


def test_terminal_summary_is_silent_on_xdist_workers(
    pytester: pytest.Pytester, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _config(pytester)
    _as_xdist_worker(config)
    _fill(("t.py::test_a", _result("shown")))
    wrapper = pytest_simulation_summary(_session(config))
    next(wrapper)
    with pytest.raises(StopIteration):
        wrapper.send(None)
    assert capsys.readouterr().out == ""


def test_terminal_wrapper_quotes_the_selected_node_and_uses_the_final_exit(
    pytester: pytest.Pytester, capsys: pytest.CaptureFixture[str]
) -> None:
    pytester.makeini(INI)
    config = pytester.parseconfigure("--sim-benchmark", "--sim-report-md=missing.md")
    session = _session(config, pytest.ExitCode.TESTS_FAILED)
    _fill(("t.py::test_a[order $1]", _result("refund", success=False)))
    wrapper = pytest_simulation_summary(session)
    next(wrapper)
    session.exitstatus = pytest.ExitCode.OK
    with pytest.raises(StopIteration):
        wrapper.send(None)
    out = capsys.readouterr().out
    assert "pytest 't.py::test_a[order $1]'" in out
    assert "missing.md" not in out
    assert out.endswith("Benchmark (non-blocking) · exit 0\n")


def test_runtest_protocol_ties_results_to_the_test_and_drops_earlier_attempts(pytester: pytest.Pytester) -> None:
    item = cast(pytest.Item, SimpleNamespace(nodeid="t.py::test_flaky", config=_config(pytester)))
    _fill(("t.py::test_flaky", _result("first attempt", success=False)), ("t.py::test_other", _result("other")))

    wrapper = pytest_runtest_protocol(item, None)
    next(wrapper)
    collector.add(_result("second attempt"))
    with pytest.raises(StopIteration) as finished:
        wrapper.send(True)

    assert finished.value.value is True
    assert [(r.test_id, r.result.name) for r in collector.records] == [
        ("t.py::test_other", "other"),
        ("t.py::test_flaky", "second attempt"),
    ]
    collector.add(_result("after the test"))
    assert collector.records[-1].test_id is None


def test_runtest_protocol_clears_the_current_test_when_the_test_raises(pytester: pytest.Pytester) -> None:
    item = cast(pytest.Item, SimpleNamespace(nodeid="t.py::test_x", config=_config(pytester)))

    wrapper = pytest_runtest_protocol(item, None)
    next(wrapper)
    with pytest.raises(RuntimeError, match="boom"):
        wrapper.throw(RuntimeError("boom"))

    collector.add(_result("later"))
    assert collector.records[-1].test_id is None


def test_configure_registers_the_marker_and_accepts_debug_with_dash_s(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)
    config = pytester.parseconfigure("--sim-debug", "-s")

    assert sim.get_config().debug is True
    assert any(line.startswith("simulation:") for line in config.getini("markers"))


def test_configure_rejects_debug_without_dash_s(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)
    with pytest.raises(pytest.UsageError, match="run it with -s"):
        pytester.parseconfigure("--sim-debug")

    assert sim.get_config().debug is False


def test_options_default_to_off(pytester: pytest.Pytester) -> None:
    config = _config(pytester)

    assert config.getoption("--sim-benchmark") is False
    assert config.getoption("--sim-debug") is False
    assert config.getoption("--sim-report") is None
    assert config.getoption("--sim-report-md") is None
    assert config.getoption("--sim-trials") is None


def test_sim_trials_sets_the_default_for_run_trials(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)
    pytester.parseconfigure("--sim-trials", "7")

    assert sim.get_config().trials == 7


def test_sim_trials_below_one_is_a_usage_error(pytester: pytest.Pytester) -> None:
    pytester.makeini(INI)

    with pytest.raises(pytest.UsageError, match="--sim-trials must be at least 1"):
        pytester.parseconfigure("--sim-trials", "0")


@pytest.mark.parametrize(("locale", "value", "error"), [("en", "255", "at least 256"), ("ru", "x", "не меньше 256")])
def test_invalid_comment_budget_is_a_localized_usage_error(
    pytester: pytest.Pytester, locale: str, value: str, error: str
) -> None:
    pytester.makeini(INI)

    with pytest.raises(pytest.UsageError, match=error):
        pytester.parseconfigure("--sim-locale", locale, "--sim-report-comment-max-bytes", value)


def _policy_suite(project: pytest.Pytester) -> None:
    project.makepyfile(
        test_scenarios=SCENARIOS.replace("scenario():", "scenario(sim_gate):")
        .replace("assert result.success, result.failure_summary()", "sim_gate(result)")
        .replace("assert result.success", "sim_gate(result)")
    )
    project.makefile(".toml", gate="fail_below = 0.5\nwarn_below = 1")


def test_gate_warn_is_green_and_all_reports_show_the_policy(project: pytest.Pytester) -> None:
    _policy_suite(project)
    result = project.runpytest_subprocess(
        "--sim-gate=gate.toml", "--sim-report=r.json", "--sim-report-md=r.md", "--sim-report-comment=ci/comment.md"
    )
    result.assert_outcomes(passed=2)
    assert result.ret == pytest.ExitCode.OK
    gate = json.loads((project.path / "r.json").read_text())["gate"]
    assert (gate["status"], gate["ordinary_passed"], gate["ordinary_verified"], gate["fail_below"]) == (
        "warn",
        1,
        2,
        0.5,
    )
    assert gate["reasons"] == ["Ordinary pass rate below warn_below"]
    markdown = (project.path / "r.md").read_text()
    assert "Suite gate: WARN" in markdown
    assert "Ordinary pass rate below warn_below" in markdown
    assert "Verification: 2/2" in markdown
    assert "trial_pass_rate=1" in markdown
    out = result.stdout.str()
    assert "Ordinary cases: 1/2 passed (minimum 100%)" in out
    assert out.index("2 passed in") < out.index("Suite gate: WARN")
    assert out.endswith("Suite gate: WARN · exit 0")
    comment = (project.path / "ci/comment.md").read_text()
    assert "Suite gate: WARN" in comment and "bad scenario" in comment and "pong" not in comment
    strict = project.runpytest_subprocess()
    strict.assert_outcomes(passed=1, failed=1)
    assert strict.ret == pytest.ExitCode.TESTS_FAILED


def test_standalone_markdown_compares_reply_times_without_a_ci_comment(project: pytest.Pytester) -> None:
    project.makepyfile(test_scenarios=SCENARIOS)
    test = "test_scenarios.py::test_good_scenario"
    project.runpytest_subprocess(test, "--sim-report=base.json").assert_outcomes(passed=1)
    project.runpytest_subprocess(test, "--sim-report-baseline=base.json", "--sim-report-md=current.md").assert_outcomes(
        passed=1
    )
    markdown = (project.path / "current.md").read_text()
    assert "Median target reply latency" in markdown and markdown.count("(n=1)") == 2


@pytest.mark.parametrize(("with_export_policy", "parallel"), [(False, False), (True, False), (True, True)])
def test_pytest_locale_reaches_reports_and_baseline_comment(
    project: pytest.Pytester, with_export_policy: bool, parallel: bool
) -> None:
    _policy_suite(project)
    baseline = project.path / "base.json"
    baseline.write_text('{"scenarios": []}', encoding="utf-8")
    args = [
        "--sim-locale=ru",
        "--sim-gate=gate.toml",
        "--sim-report=r.json",
        "--sim-report-md=r.md",
        "--sim-report-comment=comment.md",
        "--sim-report-comment-max-bytes=1100",
        f"--sim-report-baseline={baseline}",
    ]
    if parallel:
        pytest.importorskip("xdist")
        args += ["-n", "2"]
    if with_export_policy:
        policy = project.path / "export.toml"
        policy.write_text('[evidence_export]\nomit_sections = ["dialogue"]\n', encoding="utf-8")
        args.append(f"--sim-export-policy={policy}")

    result = project.runpytest_subprocess(*args)

    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=2)
    terminal = result.stdout.str()
    assert "Проверка набора: WARN" in terminal
    assert "Попытки: 1 PASS, 1 FAIL, 0 WARN." in terminal
    assert terminal.count("Проверка набора: WARN") == 1
    assert terminal.endswith("Проверка набора: WARN · код выхода 0")
    assert ("bad scenario" in terminal) != with_export_policy
    assert ("no pong" in terminal) != with_export_policy
    markdown = (project.path / "r.md").read_text(encoding="utf-8")
    assert "Обзор сценариев" in markdown
    assert "Доля успешных обычных сценариев ниже warn_below" in markdown
    comment_data = (project.path / "comment.md").read_bytes()
    assert len(comment_data) <= 1100
    comment = comment_data.decode("utf-8")
    assert "### Сравнение с базовым запуском" in comment  # noqa: RUF001
    assert "Новые" in comment
    assert "pong" not in comment
    assert ("bad scenario" not in comment) == with_export_policy
    payload = json.loads((project.path / "r.json").read_text(encoding="utf-8"))
    assert payload["gate"]["status"] == "warn"
    assert payload["gate"]["reasons"] == ["Ordinary pass rate below warn_below"]
    assert [row["status"] for row in payload["scenarios"]] == ["fail", "pass"]


def test_gate_keeps_an_independent_assertion_on_the_same_failed_scenario(project: pytest.Pytester) -> None:
    _policy_suite(project)
    path = project.path / "test_scenarios.py"
    path.write_text(path.read_text().rstrip() + "\n    assert False, 'independent failure'\n")
    result = project.runpytest_subprocess("--sim-gate=gate.toml", "--sim-report=r.json")
    result.assert_outcomes(passed=1, failed=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    gate = json.loads((project.path / "r.json").read_text())["gate"]
    assert (gate["status"], gate["pytest_exit_code_before_gate"]) == ("warn", 1)
    assert result.stdout.str().endswith("pytest failed · Suite gate: WARN · exit 1")


def test_independent_failure_leads_the_final_line_even_when_gate_passes(project: pytest.Pytester) -> None:
    _policy_suite(project)
    project.makepyfile(test_unit="def test_unit(): assert False")
    result = project.runpytest_subprocess(
        "--sim-gate=gate.toml",
        "-q",
        "test_scenarios.py::test_good_scenario",
        "test_unit.py",
        "--sim-report-comment=comment.md",
        "--sim-report-md=report.md",
    )
    result.assert_outcomes(passed=1, failed=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.stdout.str().endswith("pytest failed · Suite gate: PASS · exit 1")
    for path in ("comment.md", "report.md"):
        assert (project.path / path).read_text().splitlines()[1] == "## pytest failed · Suite gate: PASS"


@pytest.mark.parametrize("gated", [False, True])
def test_refund_summary_at_80_columns(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, gated: bool) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    pytester.makeini("[pytest]\npythonpath = .")
    examples = Path(__file__).resolve().parents[1] / "examples"
    for name in ("refund_agent.py", "refund-gate.toml"):
        shutil.copyfile(examples / name, pytester.path / name)
    spec = (examples / "refund-once.toml").read_text()
    (pytester.path / "refund-once.toml").write_text(
        spec.replace("scripted = true", "scripted = true, allow_duplicate = true")
    )
    args = ["--sim-gate=refund-gate.toml", "--sim-trials=5"] if gated else []
    run = pytester.runpytest_subprocess("-q", "refund-once.toml", "--sim-report=out.json", *args)
    assert run.ret == pytest.ExitCode.TESTS_FAILED
    out = run.stdout.str()
    assert out.count("Order 1042 has a duplicate refund.") == 1
    assert "Expected items: 1 · Observed: 2" in out
    assert "4900" not in out
    assert "Rerun: pytest refund-once.toml::refund-once" in out
    assert "Report: out.json" in out
    count = "1 passed in" if gated else "1 failed in"
    assert out.index(count) < out.index("Order 1042")
    assert out.endswith("Suite gate: FAIL · exit 1" if gated else "Simulations: FAIL · exit 1")
    if gated:
        assert out.count("Trial ") == 1 and "Trial 1/5: FAIL" in out
        assert out.count("Attempts: 0 PASS, 5 FAIL, 0 WARN.") == 1
        assert len(out.splitlines()) <= 14


def test_gate_tracks_skipped_deselected_and_deleted_expected_cases(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        test_suite="""
        import pytest
        @pytest.mark.simulation
        @pytest.mark.skip(reason="unavailable")
        def test_skipped(): pass
        def test_plain(): pass
        def test_deselected(): pass
    """
    )
    pytester.makefile(
        ".toml",
        gate="""
        [[scenario]]
        test_id = "test_suite.py::test_deselected"
        name = "refund"
        critical = true
        [[scenario]]
        test_id = "test_suite.py::test_deleted"
        name = "other refund"
        critical = true
    """,
    )
    result = pytester.runpytest_subprocess("--sim-gate=gate.toml", "-k", "not deselected", "--sim-report=r.json")
    result.assert_outcomes(passed=1, skipped=1, deselected=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    gate = json.loads((pytester.path / "r.json").read_text())["gate"]
    assert (gate["verified"], gate["total"], gate["status"]) == (0, 3, "fail")
    assert [case["name"] for case in gate["cases"]] == ["other refund", "refund", None]


def test_gate_empty_selection_preserves_pytest_status_and_discovery(pytester: pytest.Pytester) -> None:
    pytester.makefile(".toml", gate="# policy")
    empty = pytester.runpytest_subprocess("--sim-gate=gate.toml", "--sim-report=r.json")
    assert empty.ret == pytest.ExitCode.NO_TESTS_COLLECTED
    assert json.loads((pytester.path / "r.json").read_text())["gate"]["status"] == "fail"
    pytester.makepyfile(test_unit="def test_one(): pass")
    discovery = pytester.runpytest_subprocess("--sim-gate=gate.toml", "--collect-only")
    assert discovery.ret == pytest.ExitCode.OK


def test_gate_rejects_conflicting_options_and_bad_policy(pytester: pytest.Pytester) -> None:
    pytester.makefile(".toml", gate="fail_below = 2")
    for args in (["--sim-gate=gate.toml", "--sim-benchmark"], ["--sim-gate=gate.toml"], ["--sim-gate=missing.toml"]):
        result = pytester.runpytest_subprocess(*args)
        assert result.ret == pytest.ExitCode.USAGE_ERROR
        assert "--sim-gate" in result.stderr.str()


def test_gate_forwards_xdist_selection_and_artifact_location(pytester: pytest.Pytester) -> None:
    pytester.makefile(".toml", gate="min_verification = 1")
    worker = _config(pytester, "--sim-gate=gate.toml")
    output = _as_xdist_worker(worker)
    from simulhausen.pytest_plugin import pytest_collection_finish

    item = SimpleNamespace(nodeid="t.py::test_skipped", get_closest_marker=lambda name: True)
    pytest_collection_finish(cast(pytest.Session, SimpleNamespace(config=worker, items=[item])))
    result = _result("artifact")
    result.attempt_id, result.artifact_dir = "abc", "/work/abc"
    _fill(("t.py::test_run", result))
    pytest_sessionfinish(_session(worker), 0)
    collector.clear()
    controller = pytester.parseconfigure("--sim-gate=gate.toml", "--sim-report=r.json")
    pytest_testnodedown(SimpleNamespace(config=controller, workeroutput=output), None)
    session = _session(controller)
    pytest_sessionfinish(session, 0)
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    payload = json.loads((pytester.path / "r.json").read_text())
    assert payload["gate"]["reasons"] == ["Verification coverage below min_verification"]
    assert (payload["gate"]["total"], payload["gate"]["verified"]) == (2, 1)
    assert (payload["scenarios"][0]["attempt_id"], payload["scenarios"][0]["artifact_dir"]) == ("abc", "/work/abc")


def test_gate_outage_is_unverified_and_does_not_count_as_product_failure(project: pytest.Pytester) -> None:
    _policy_suite(project)
    project.makepyfile(
        test_outage="""
        from types import SimpleNamespace

        import pytest
        from agno.run.base import RunStatus

        import simulhausen as sim
        from simulhausen import agents

        class OfflineJudgeBackend:
            def __init__(self, **kwargs):
                pass

            async def arun(self, prompt):
                return SimpleNamespace(content="judge unavailable", status=RunStatus.error)

        @pytest.mark.asyncio
        async def test_unavailable(sim_gate, monkeypatch):
            monkeypatch.setattr(agents, "Agent", OfflineJudgeBackend)
            target = sim.function_adapter(lambda turn: "hello")
            judge = sim.JudgeAgent(model=object(), criteria=["The reply acknowledges the greeting"])
            script = [sim.user("Hi"), sim.agent(), sim.judge()]
            sim_gate(await sim.run_trials("offline", "", [target, judge], script, trials=3))
    """
    )
    result = project.runpytest_subprocess("--sim-gate=gate.toml", "--sim-report=r.json")
    result.assert_outcomes(passed=3)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    payload = json.loads((project.path / "r.json").read_text())
    gate = payload["gate"]
    assert (gate["status"], gate["verified"], gate["total"], gate["ordinary_verified"]) == ("fail", 2, 3, 2)
    assert gate["reasons"] == ["Verification coverage below min_verification"]
    offline = next(case for case in gate["cases"] if case["name"] == "offline")
    assert (offline["status"], offline["warned"], offline["failed"]) == ("unverified", 3, 0)
    attempts = [attempt for attempt in payload["scenarios"] if attempt["name"] == "offline"]
    assert len(attempts) == 3
    out = result.stdout.str()
    assert "Trial 1/3: WARN" in out and "Error (harness)" in out
    assert out.endswith("Suite gate: FAIL · exit 1")
    assert all(attempt["harness_error"] and "judge unavailable" in attempt["failure_reason"] for attempt in attempts)


@pytest.mark.parametrize("parallel", [False, True])
def test_gate_records_a_distinct_stream_for_each_attempt(project: pytest.Pytester, parallel: bool) -> None:
    if parallel:
        pytest.importorskip("xdist")
    _policy_suite(project)
    args = ["-n", "2"] if parallel else ["-s"]
    result = project.runpytest_subprocess(*args, "--sim-events=events", "--sim-gate=gate.toml", "--sim-report=r.json")
    assert result.ret == pytest.ExitCode.OK
    payload = json.loads((project.path / "r.json").read_text())
    assert payload["gate"]["status"] == "warn"
    paths = sorted((project.path / "events").glob("*.jsonl"))
    assert len(paths) == 2
    assert {json.loads(path.read_text().splitlines()[0])["attempt_id"] for path in paths} == {
        record["attempt_id"] for record in payload["scenarios"]
    }
    if not parallel:
        assert all(f"Simulation events: events/{path.name}" in result.stdout.str() for path in paths)
