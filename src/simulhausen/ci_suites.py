"""Consume an immutable Laravel suite release in pytest without contacting the admin application."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Annotated, Any, Literal
from uuid import UUID  # noqa: TC003 - Pydantic resolves wire schema annotations at runtime.

import pytest
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from simulhausen.harbor.spec import load_scenarios, select_scenario
from simulhausen.policy import CaseRule, GatePolicy, Rate, evaluate
from simulhausen.pytest_files import ScenarioItem

if TYPE_CHECKING:
    from collections.abc import Iterator

    from simulhausen.harbor.spec import ScenarioSpec
    from simulhausen.policy import CaseKey, GateDecision
    from simulhausen.reporting import ScenarioRecord

type Attempts = Annotated[int, Field(ge=1, le=100)]


class SuiteUnavailable(RuntimeError):
    """The required release artifact could not be read."""


class _WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class _Rule(_WireModel):
    case_id: UUID | None = None
    scenario_id: str | None = None
    test_id: str | None = None  # The Laravel compatibility spelling for a stable scenario ID.
    name: str | None = None
    critical: bool = False
    attempts: Attempts | None = None
    trial_pass_rate: Rate | None = None
    min_judged_fraction: Rate | None = None


class _Policy(_WireModel):
    attempts: Attempts = 1
    trial_pass_rate: Rate = 1
    min_judged_fraction: Rate = 1
    fail_below: Rate = 1
    warn_below: Rate = 1
    min_verification: Rate = 1
    scenario: list[_Rule] = Field(default_factory=list)


class _Snapshot(_WireModel):
    scenario: UUID
    scenario_id: str
    name: str
    source: Literal["git", "admin"]
    revision: UUID
    format: Literal["toml", "json"]
    scenario_text: str
    scenario_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    git_source_id: str | None = None
    git_commit: str | None = None
    git_path: str | None = None


class _Manifest(_WireModel):
    version: StrictInt = Field(ge=1, le=1)
    suite: UUID
    release: UUID
    release_version: int | None = Field(default=None, ge=1)
    name: str
    policy: _Policy
    scenarios: list[_Snapshot] = Field(min_length=1)

    @field_validator("policy", mode="before")
    @classmethod
    def _empty_php_array(cls, value: object) -> object:
        return {} if value == [] else value


@dataclass(frozen=True)
class PublishedCase:
    nodeid: str
    spec: ScenarioSpec
    attempts: int
    rule: CaseRule
    provenance: dict[str, Any]


@dataclass(frozen=True)
class PublishedSuite:
    path: Path
    digest: str
    suite: UUID
    release: UUID
    environment: str
    cases: list[PublishedCase]
    policy: GatePolicy

    @classmethod
    def load(cls, path: Path, registry_path: Path, environment: str) -> PublishedSuite:
        from simulhausen.remote_runner.registry import EnvironmentRegistry

        if path.suffix.lower() != ".json":
            raise ValueError("the suite manifest must be a .json file")
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise SuiteUnavailable("Required suite release unavailable (unverified)") from exc
        manifest = _Manifest.model_validate_json(raw)
        registry = EnvironmentRegistry.from_file(registry_path, environment)
        if registry.backend != "local":
            raise ValueError("--sim-suite requires a local registry environment")
        ids = {snapshot.scenario: snapshot.scenario_id for snapshot in manifest.scenarios}
        if len(ids) != len(manifest.scenarios):
            raise ValueError("duplicate source record UUID in published suite")
        rules: dict[UUID | str, _Rule] = {}
        for rule in manifest.policy.scenario:
            stable = rule.scenario_id or rule.test_id
            key = rule.case_id or stable
            if rule.case_id is not None:
                if rule.case_id not in ids or (stable is not None and stable != ids[rule.case_id]):
                    raise ValueError("policy rule references an unknown or mismatched case_id")
            elif stable not in ids.values():
                raise ValueError("policy rule references an unknown scenario_id")
            if key is None or key in rules:
                raise ValueError("missing or duplicate policy case selector")
            rules[key] = rule

        cases = []
        # The original declaration loader validates multi-scenario documents and their shared defaults.
        # Neither Git paths nor any strings from the release choose a filesystem destination.
        with TemporaryDirectory() as directory:
            for snapshot in manifest.scenarios:
                content = snapshot.scenario_text.encode("utf-8")
                if hashlib.sha256(content).hexdigest() != snapshot.scenario_sha256:
                    raise ValueError(f"{snapshot.scenario}: declaration SHA-256 mismatch")
                declaration = Path(directory) / f"declaration.{snapshot.format}"
                declaration.write_bytes(content)
                spec = select_scenario(load_scenarios(declaration), snapshot.scenario_id)
                spec.require_gradable()
                # Only a two-key registered target selector crosses from QA data into local executable configuration.
                target, resolution = registry.target(spec.target)
                nodeid = f"suite-{manifest.release}::{snapshot.scenario}-{spec.id}"
                settings = rules.get(snapshot.scenario) or rules.get(spec.id) or _Rule()
                rule = CaseRule(
                    test_id=nodeid,
                    name=spec.name,
                    critical=settings.critical,
                    trial_pass_rate=settings.trial_pass_rate,
                    min_judged_fraction=settings.min_judged_fraction,
                )
                provenance = snapshot.model_dump(mode="json", exclude={"scenario_text"})
                provenance.update(test_id=nodeid, target=resolution)
                cases.append(
                    PublishedCase(
                        nodeid,
                        spec.model_copy(update={"target": target}),
                        settings.attempts or manifest.policy.attempts,
                        rule,
                        provenance,
                    )
                )
        if sum(case.attempts for case in cases) > 500:
            raise ValueError("a published suite can schedule at most 500 attempts")
        policy = GatePolicy.model_validate(
            {
                **manifest.policy.model_dump(exclude={"attempts", "scenario"}),
                "scenario": [case.rule for case in cases],
            }
        )
        return cls(path, hashlib.sha256(raw).hexdigest(), manifest.suite, manifest.release, environment, cases, policy)

    def report(self) -> dict[str, Any]:
        return {
            "suite": str(self.suite),
            "release": str(self.release),
            "manifest_sha256": self.digest,
            "environment": self.environment,
            "cases": [dict(case.provenance, attempts=case.attempts) for case in self.cases],
        }

    def decide(self, records: list[ScenarioRecord]) -> GateDecision:
        planned: dict[CaseKey, int] = {(case.nodeid, case.spec.name): case.attempts for case in self.cases}
        members = [record for record in records if (record.test_id, record.result.name) in planned]
        return evaluate(self.policy, members, scheduled=planned)


SUITE = pytest.StashKey[PublishedSuite]()


class PublishedFile(pytest.File):
    def collect(self) -> Iterator[pytest.Item]:
        for case in self.config.stash[SUITE].cases:
            item = ScenarioItem.from_parent(
                self,
                name=case.nodeid.split("::")[-1],
                nodeid=case.nodeid,
                spec=case.spec,
                published_attempts=case.attempts,
            )
            item.add_marker("simulation")
            yield item


def add_options(group: pytest.OptionGroup) -> None:
    group.addoption(
        "--sim-suite", type=Path, metavar="RELEASE.json", help="run the pinned Laravel suite release offline"
    )
    group.addoption("--sim-registry", type=Path, metavar="PATH", help="local developer-owned environment registry")
    group.addoption("--sim-environment", metavar="NAME", help="local registry environment for --sim-suite")


def configure_suite(config: pytest.Config) -> None:
    path = config.getoption("--sim-suite")
    registry = config.getoption("--sim-registry")
    environment = config.getoption("--sim-environment")
    if path is None and registry is None and environment is None:
        return
    if not (path and registry and environment):
        raise pytest.UsageError("use --sim-suite, --sim-registry and --sim-environment together")
    if (
        config.getoption("--sim-gate") is not None
        or config.getoption("--sim-trials") is not None
        or config.getoption("--sim-benchmark")
    ):
        raise pytest.UsageError(
            "--sim-suite pins the policy and attempts; omit --sim-gate, --sim-trials and --sim-benchmark"
        )
    try:
        suite = PublishedSuite.load(path.resolve(), registry, environment)
    except (ValueError, TypeError, OSError) as exc:
        raise pytest.UsageError(f"--sim-suite {path}: {exc}") from exc
    expected = getattr(config, "workerinput", {}).get("simulhausen_published_suite")
    if expected is not None and expected != suite.report():
        raise pytest.UsageError(
            "xdist worker resolved a different release manifest or target registration from its controller"
        )
    config.stash[SUITE] = suite
    if config.args_source != pytest.Config.ArgsSource.ARGS:
        config.args = []
    if not any(Path(arg.split("::", 1)[0]).resolve() == suite.path for arg in config.args):
        config.args.append(str(suite.path))
