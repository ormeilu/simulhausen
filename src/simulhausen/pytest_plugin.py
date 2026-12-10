"""pytest plugin, registered through the ``pytest11`` entry point.

Simulation test modes:

- plain pytest: failing scenarios fail the run like any other test;
- gate (``--sim-gate=PATH``): apply a TOML suite policy to collected outcomes;
- benchmark (``--sim-benchmark``): failures land in the report and the exit
  code is 0, so the CI job stays green and the outcome goes to a PR/MR comment.

Either way a rich summary is printed after the run, and markdown/JSON reports
are written when their paths are given. Without simulation results it stays quiet.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from simulhausen import ci_suites
from simulhausen._comment_budget import comment_max_bytes
from simulhausen._report_locale import REPORT_LOCALES
from simulhausen.config import configure
from simulhausen.diff import diff_reports, load_report
from simulhausen.events import event_streams
from simulhausen.evidence_export import EvidenceExportError, EvidenceExportPolicy
from simulhausen.policy import GateDecision, GatePolicy, evaluate
from simulhausen.pytest_export import EXPORT, WORKER_EXPORT_KEY, ExportSession, check_destinations, publish_report
from simulhausen.pytest_files import add_artifact_option, announce_stream
from simulhausen.pytest_files import pytest_collect_file as collect_scenario_file
from simulhausen.reporting import (
    ScenarioRecord,
    _observe_snapshot_reports,
    _render_comment,
    _render_markdown,
    _report_payload,
    collector,
    deserialize_records,
    render_console,
    serialize_records,
    to_comment,
    to_json,
    to_markdown,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from simulhausen.types import ScenarioResult, TrialsResult

_WORKER_RECORDS_KEY = "simulhausen_records"
_WORKER_SELECTED_KEY = "simulhausen_selected"
_WORKER_BUDGET_KEY = "simulhausen_evidence_budget"
_WORKER_COUNT = pytest.StashKey[int]()
_POLICY = pytest.StashKey[GatePolicy]()
_SELECTED = pytest.StashKey[set[str]]()
_DECISION = pytest.StashKey[GateDecision]()
_BASELINE = pytest.StashKey[dict[str, Any]]()


def _is_xdist_worker(config: pytest.Config) -> bool:
    return hasattr(config, "workerinput")


def _ordered_records() -> list[ScenarioRecord]:
    """Stable order no matter which xdist worker finished first."""
    return sorted(collector.records, key=lambda record: (record.test_id or "", record.result.name))


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("simulhausen", "scenario simulations (simulhausen)")
    group.addoption(
        "--sim-benchmark",
        action="store_true",
        default=False,
        help="benchmark mode: collect the scenario report and exit 0 even when scenarios fail",
    )
    group.addoption("--sim-gate", metavar="PATH", help="evaluate the simulation suite with the TOML policy at PATH")
    group.addoption("--sim-events", type=Path, metavar="DIR", help="stream live per-attempt JSONL events to DIR")
    group.addoption("--sim-export-policy", type=Path, metavar="PATH", help="filter shareable reports and attempt files")
    add_artifact_option(group)
    ci_suites.add_options(group)
    group.addoption("--sim-report-comment", metavar="PATH", help="write a short evidence-free Markdown CI comment")
    group.addoption(
        "--sim-report-comment-max-bytes",
        metavar="BYTES",
        help="limit the UTF-8 bytes in the CI comment (default: 900000 on GitLab CI, elsewhere 60000)",
    )
    group.addoption(
        "--sim-locale",
        choices=REPORT_LOCALES,
        default="en",
        help="language for human-readable simulation reports (default: en)",
    )
    group.addoption(
        "--sim-report-baseline",
        type=Path,
        metavar="BASE.json",
        help="compare against BASE.json in the Markdown report and CI comment",
    )
    group.addoption("--sim-report", default=None, metavar="PATH", help="write the JSON scenario report to PATH")
    group.addoption(
        "--sim-report-evidence",
        action="store_true",
        default=False,
        help=(
            "add every judge call's evidence (criteria, additional context, references, tool arguments and "
            "results) to the --sim-report JSON, to debug or replay verdicts"
        ),
    )
    group.addoption(
        "--sim-report-md",
        default=None,
        metavar="PATH",
        help="write the markdown scenario report (for a PR/MR comment) to PATH",
    )
    group.addoption(
        "--sim-trials",
        type=int,
        default=None,
        metavar="N",
        help="how many times run_trials() plays a scenario when the test does not say (default: 3)",
    )
    group.addoption(
        "--sim-debug",
        action="store_true",
        default=False,
        help="debug mode: type the simulated user's messages yourself (needs -s)",
    )


class _BenchmarkFailures:
    """Track failed call reports on the controller, including reports forwarded by xdist."""

    def __init__(self) -> None:
        self.failed_calls: list[str] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when == "call" and report.failed:
            self.failed_calls.append(report.nodeid)

    def only_scenario_failures(self, session: pytest.Session) -> bool:
        # Setup, teardown and collection errors also increment testsfailed. Any
        # such error must preserve pytest's exit code, even on a simulation item.
        failed_scenarios = {record.test_id for record in collector.records if not record.result.success}
        return (
            bool(self.failed_calls)
            and len(self.failed_calls) == session.testsfailed
            and all(nodeid in failed_scenarios for nodeid in self.failed_calls)
        )


def pytest_configure(config: pytest.Config) -> None:
    try:
        comment_max_bytes(config.getoption("--sim-report-comment-max-bytes"), locale=config.getoption("--sim-locale"))
    except ValueError as exc:
        raise pytest.UsageError(f"--sim-report-comment-max-bytes: {exc}") from exc
    if path := config.getoption("--sim-export-policy"):
        try:
            policy = EvidenceExportPolicy.load(path)
            worker_limit = getattr(config, "workerinput", {}).get(_WORKER_BUDGET_KEY)
            config.stash[EXPORT] = (
                ExportSession(policy) if worker_limit is None else ExportSession(policy, worker_limit=worker_limit)
            )
            check_destinations(config)
        except (OSError, EvidenceExportError) as exc:
            raise pytest.UsageError(f"--sim-export-policy: {exc}") from exc
    try:
        ci_suites.configure_suite(config)
    except ci_suites.SuiteUnavailable as exc:
        if not _is_xdist_worker(config) and not config.option.collectonly:
            gate = replace(
                evaluate(GatePolicy(), []),
                reasons=["Required suite release unavailable (unverified)" if EXPORT in config.stash else str(exc)],
                pytest_exit_code_before_gate=int(pytest.ExitCode.USAGE_ERROR),
            )
            _write_reports(config, [], gate)
        raise pytest.UsageError(str(exc)) from exc
    if not _is_xdist_worker(config) and (baseline := config.getoption("--sim-report-baseline")):
        try:
            config.stash[_BASELINE] = load_report(baseline)
        except ValueError as exc:
            raise pytest.UsageError(f"--sim-report-baseline: {exc}") from exc
    if (gate_path := config.getoption("--sim-gate")) is not None:
        if config.getoption("--sim-benchmark"):
            raise pytest.UsageError("--sim-gate and --sim-benchmark are mutually exclusive")
        if not _is_xdist_worker(config):
            try:
                config.stash[_POLICY] = GatePolicy.load(Path(gate_path))
            except (OSError, ValueError) as exc:
                raise pytest.UsageError(f"--sim-gate {gate_path}: {exc}") from exc
    if config.getoption("--sim-benchmark"):
        config.pluginmanager.register(_BenchmarkFailures(), "simulhausen-benchmark-failures")
    config.addinivalue_line("markers", "simulation: scenario simulation test that calls real LLMs")
    if config.getoption("--sim-debug"):
        # Debug mode reads stdin, and capturing starts before plugins configure,
        # so it cannot be switched off from here.
        if config.getoption("capture") != "no":
            raise pytest.UsageError("--sim-debug reads your messages from stdin: run it with -s")
        configure(debug=True)
    if (trials := config.getoption("--sim-trials")) is not None:
        if trials < 1:
            raise pytest.UsageError("--sim-trials must be at least 1")
        configure(trials=trials)


@pytest.fixture
def sim_gate(request: pytest.FixtureRequest) -> Callable[[ScenarioResult | TrialsResult], None]:
    """Assert a runner outcome in plain pytest, or delegate it to the active suite policy."""

    def check(outcome: ScenarioResult | TrialsResult) -> None:
        if not request.config.getoption("--sim-gate") and not outcome.success:
            pytest.fail(outcome.failure_summary())

    return check


def pytest_collect_file(file_path: Path, parent: pytest.Collector) -> pytest.File | None:
    suite = parent.config.stash.get(ci_suites.SUITE, None)
    if suite is not None and file_path == suite.path:
        return ci_suites.PublishedFile.from_parent(parent, path=file_path)
    return collect_scenario_file(file_path, parent)


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_setupnodes(config: pytest.Config, specs: list[Any]) -> None:
    config.stash[_WORKER_COUNT] = len(specs)


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node: Any) -> None:
    suite = node.config.stash.get(ci_suites.SUITE, None)
    if suite is not None:
        node.workerinput["simulhausen_published_suite"] = suite.report()
    if export := node.config.stash.get(EXPORT, None):
        node.workerinput[_WORKER_BUDGET_KEY] = export.worker_budget(node.config.stash.get(_WORKER_COUNT, 1))


def pytest_collection_finish(session: pytest.Session) -> None:
    if session.config.getoption("--sim-gate"):
        session.config.stash[_SELECTED] = {
            item.nodeid for item in session.items if item.get_closest_marker("simulation") is not None
        }


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None, object, object]:
    # Tie scenario results (run() -> collector.add) to the test's nodeid.
    # Plain reports retain the last run. A gate needs earlier trials for critical failures to stay sticky.
    if not item.config.getoption("--sim-gate") and ci_suites.SUITE not in item.config.stash:
        collector.drop_test_records(item.nodeid)
    collector.set_current_test(item.nodeid)
    events = item.config.getoption("--sim-events")
    try:
        with event_streams(events, on_open=announce_stream) if events else nullcontext():
            return (yield)
    finally:
        collector.set_current_test(None)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    config = session.config
    evidence = bool(config.getoption("--sim-report-evidence"))
    export = config.stash.get(EXPORT, None)
    if export is not None and exitstatus in (pytest.ExitCode.INTERRUPTED, pytest.ExitCode.INTERNAL_ERROR):
        export.incomplete = True
    if _is_xdist_worker(config):
        payload = serialize_records(_ordered_records(), evidence=evidence or export is not None, _snapshot_details=True)
        workeroutput = config.workeroutput  # ty: ignore[unresolved-attribute]
        workeroutput[_WORKER_RECORDS_KEY] = payload
        if export is not None:
            workeroutput[WORKER_EXPORT_KEY] = (
                export.incomplete,
                export.redactor.observations(),
                export.staged,
            )
        if _SELECTED in config.stash:
            workeroutput[_WORKER_SELECTED_KEY] = sorted(config.stash[_SELECTED])
        return
    records = _ordered_records()
    gate = None
    suite = config.stash.get(ci_suites.SUITE, None)
    if suite is not None and not config.option.collectonly:
        gate = suite.decide(records)
    elif _POLICY in config.stash and not config.option.collectonly:
        gate = evaluate(config.stash[_POLICY], records, config.stash.get(_SELECTED, set()))
    if gate is not None:
        gate = replace(gate, pytest_exit_code_before_gate=int(session.exitstatus))
        config.stash[_DECISION] = gate
        if gate.status == "fail" and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if records or gate is not None:
        _write_reports(config, records, gate)
    failures = config.pluginmanager.get_plugin("simulhausen-benchmark-failures")
    if (
        exitstatus == pytest.ExitCode.TESTS_FAILED
        and isinstance(failures, _BenchmarkFailures)
        and failures.only_scenario_failures(session)
    ):
        session.exitstatus = pytest.ExitCode.OK


def _write_reports(config: pytest.Config, records: list[ScenarioRecord], gate: GateDecision | None) -> None:
    locale = config.getoption("--sim-locale")
    max_bytes = comment_max_bytes(config.getoption("--sim-report-comment-max-bytes"), locale=locale)
    evidence = bool(config.getoption("--sim-report-evidence"))
    suite = config.stash.get(ci_suites.SUITE, None)
    published = suite.report() if suite else None
    comparison = None
    if _BASELINE in config.stash and (config.getoption("--sim-report-md") or config.getoption("--sim-report-comment")):
        head = _report_payload(records, gate=gate, suite=published)
        comparison = diff_reports(config.stash[_BASELINE], head)
    if export := config.stash.get(EXPORT, None):
        redactor = export.redactor
        if export.incomplete:
            raise pytest.UsageError("--sim-export-policy: an attempt's evidence could not be inspected")
        try:
            check_destinations(config)
            redactor.observe(_report_payload(records, evidence=True, gate=gate, suite=published))
            _observe_snapshot_reports(records, redactor)
            renderers = (
                (
                    "--sim-report-md",
                    lambda: _render_markdown(
                        records, gate=gate, redactor=redactor, locale=locale, comparison=comparison
                    ),
                ),
                (
                    "--sim-report-comment",
                    lambda: _render_comment(
                        records,
                        gate=gate,
                        comparison=comparison,
                        anonymous=True,
                        locale=locale,
                        artifact_dirs=frozenset(path for path, _ in export.staged),
                        max_bytes=max_bytes,
                    ),
                ),
                (
                    "--sim-report",
                    lambda: json.dumps(
                        redactor.project(_report_payload(records, evidence=evidence, gate=gate, suite=published)),
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
            )
            # Prepare every requested report before exposing any of them.
            rendered = [
                (Path(target), render()) for option, render in renderers if (target := config.getoption(option))
            ]
            export.publish(locale=locale)
            for path, content in rendered:
                publish_report(path, content)
        except (OSError, EvidenceExportError) as exc:
            raise pytest.UsageError(f"--sim-export-policy: {exc}") from exc
        return
    legacy_renderers: tuple[tuple[str, Callable[[list[ScenarioRecord]], str]], ...] = (
        (
            "--sim-report",
            lambda records: to_json(records, evidence=evidence, gate=gate, suite=published),
        ),
        ("--sim-report-md", lambda records: to_markdown(records, gate=gate, locale=locale, comparison=comparison)),
        (
            "--sim-report-comment",
            lambda records: to_comment(records, gate=gate, comparison=comparison, locale=locale, max_bytes=max_bytes),
        ),
    )
    for option, render in legacy_renderers:
        if target := config.getoption(option):
            path = Path(target)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render(records), encoding="utf-8", newline="\n")


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: Any, error: object) -> None:
    """Merge worker-local results into the pytest-xdist controller."""
    workeroutput = getattr(node, "workeroutput", {})
    if selected := workeroutput.get(_WORKER_SELECTED_KEY):
        node.config.stash.setdefault(_SELECTED, set()).update(selected)
    if payload := workeroutput.get(_WORKER_RECORDS_KEY, []):
        collector.records.extend(deserialize_records(payload))
    config = getattr(node, "config", None)
    if config is not None and (export := config.stash.get(EXPORT, None)):
        sent = workeroutput.get(WORKER_EXPORT_KEY)
        if error is not None or sent is None:
            export.incomplete = True
        else:
            incomplete, values, staged = sent
            export.incomplete |= incomplete
            try:
                export.redactor.add_observations(values)
                export.add_staged(staged)
            except EvidenceExportError:
                export.incomplete = True


def pytest_terminal_summary(terminalreporter: object, exitstatus: int, config: pytest.Config) -> None:
    gate = config.stash.get(_DECISION, None)
    if (collector.records or gate is not None) and not _is_xdist_worker(config):
        render_console(_ordered_records(), gate=gate, locale=config.getoption("--sim-locale"))
