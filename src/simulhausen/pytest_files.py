"""Collect declarative scenarios as pytest items using the same execution path as Harbor."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

from simulhausen._provenance import declaration_provenance, observed_provenance
from simulhausen._report_locale import ReportMessages
from simulhausen._snapshot_report import failure_summary
from simulhausen.events import _capture_event_streams, event_streams
from simulhausen.harbor.errors import ConfigError
from simulhausen.harbor.judge import write_judge_outputs
from simulhausen.harbor.play import play_and_judge
from simulhausen.harbor.spec import load_scenarios
from simulhausen.harbor.transcript import write_play_outputs
from simulhausen.pytest_export import EXPORT
from simulhausen.reporting import collector

if TYPE_CHECKING:
    from collections.abc import Iterator

    from simulhausen.harbor.spec import ScenarioSpec
    from simulhausen.types import ScenarioResult


def _failure(result: ScenarioResult, msg: ReportMessages) -> str:
    """Leave snapshot values to the structured summary. Keep unrelated errors intact."""
    report = result._snapshot_report
    if report is None:
        return result.failure_summary()
    failed = [
        msg("Snapshot {snapshot}", snapshot=check.snapshot)
        for check in report.checks
        if result.verdicts[report.criterion_count + check.number - 1].failed
    ]
    if not failed:
        return result.failure_summary()
    return "\n".join(filter(None, [failure_summary(result), *failed]))


def add_artifact_option(group: pytest.OptionGroup) -> None:
    group.addoption(
        "--sim-artifacts",
        type=Path,
        metavar="DIR",
        help="save events, transcript and checks per declarative attempt (private without an export policy)",
    )


def announce_stream(msg: ReportMessages, path: Path) -> None:
    print(msg("Simulation events: {path}", path=path), flush=True)


def pytest_collect_file(file_path: Path, parent: pytest.Collector) -> pytest.File | None:
    if file_path.suffix.lower() not in {".json", ".toml"}:
        return None
    if parent.session.isinitpath(file_path) or file_path.stem.endswith(".scenario"):
        return ScenarioFile.from_parent(parent, path=file_path)
    return None


class ScenarioFile(pytest.File):
    def collect(self) -> Iterator[pytest.Item]:
        try:
            for spec in load_scenarios(self.path):
                spec.require_gradable()
                if spec.target is None:
                    raise self.CollectError(f"{spec.id}: declare the target to run this scenario with pytest")
                item = ScenarioItem.from_parent(self, name=spec.id, spec=spec)
                item.add_marker("simulation")
                yield item
        except ConfigError as exc:
            raise self.CollectError(str(exc)) from exc


class ScenarioItem(pytest.Item):
    def __init__(self, *, spec: ScenarioSpec, published_attempts: int | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.spec = spec
        self.published_attempts = published_attempts

    def runtest(self) -> None:
        asyncio.run(self._attempts())

    def reportinfo(self) -> tuple[Path, int, str]:
        # Pytest requires a source line when reporting a skipped non-Python item.
        return self.path, 0, self.name

    async def _attempts(self) -> None:
        assert self.spec.target is not None
        count = self.published_attempts or self.config.getoption("--sim-trials") or 1
        artifacts: Path | None = self.config.getoption("--sim-artifacts")
        locale = self.config.getoption("--sim-locale")
        msg = ReportMessages(locale)
        export = self.config.stash.get(EXPORT, None)
        failures = []
        for trial in range(1, count + 1):
            provenance = declaration_provenance(self.spec)
            root = artifacts / self.spec.id if artifacts is not None and export is None else artifacts
            output = root / uuid4().hex if root is not None else None
            legacy = output if export is None else None
            if legacy is not None:
                legacy.mkdir(mode=0o700, parents=True)
                print(msg("Trial {trial}/{total}: {status}", trial=trial, total=count, status=legacy), flush=True)
            with export.capture() if export is not None else nullcontext():
                with (
                    event_streams(legacy / "events", on_open=partial(announce_stream, msg))
                    if legacy
                    else nullcontext(),
                    _capture_event_streams() if export is not None and output else nullcontext({}) as events,
                ):
                    judgement = await play_and_judge(
                        self.spec,
                        self.spec.target,
                        on_played=partial(write_play_outputs, legacy, locale=locale) if legacy else None,
                    )
                if export is not None:
                    export.stage(judgement, output, events)
            result = judgement.result
            collector._record_provenance(result, provenance | observed_provenance(judgement))
            if count > 1:
                result.trial, result.trials = trial, count
            if output is not None:
                result.artifact_dir = str(output)
            if legacy is not None:
                write_judge_outputs(legacy, judgement, locale=locale)
            if not result.success and self.published_attempts is None and not self.config.getoption("--sim-gate"):
                reason = msg("Outcome: {status}", status=result.status.upper()) if export else _failure(result, msg)
                failures.append(msg("Trial {trial}/{total}: {status}", trial=trial, total=count, status=reason))
        if failures:
            pytest.fail("\n".join(failures), pytrace=False)
