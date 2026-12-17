"""``simulhausen harbor export``: one Harbor task directory per scenario.

This is Harbor's adapter pattern: a generator that renders benchmark items into task
directories, here one per scenario. Each task gets ``task.toml``, ``instruction.md`` (the
scenario description, which Harbor hands to the agent as its instruction), an
``environment/Dockerfile`` with simulhausen and the model SDKs preinstalled, and
``tests/`` with the full scenario and a ``test.sh`` that writes the reward.

Two modes decide which phase plays the dialogue:

* ``agent`` (default): the agent phase plays it, through a Harbor agent that runs
  ``simulhausen harbor play`` in the task container (:mod:`simulhausen.harbor.agents`), and
  the verifier grades the transcript with ``simulhausen harbor judge``. The image carries
  the scenario without its criteria; the full scenario reaches the container only with
  the verifier's ``tests/``.
* ``verifier``: the verifier plays and grades in one go (``simulhausen harbor run``) and
  the agent phase does nothing (``harbor run -a nop``). Harbor needs no simulhausen then,
  but its agent column says ``nop``.

Secrets never go into the files: ``[verifier.env]`` passes host variables through by
name (``"${OPENAI_API_KEY}"``), resolved by Harbor when the job starts.
"""

from __future__ import annotations

import json
import logging
import math
import re
import shlex
import shutil
import tomllib
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, distribution
from typing import TYPE_CHECKING, Any, Final, Literal
from urllib.parse import urlsplit

from simulhausen import __version__
from simulhausen.harbor.errors import ConfigError
from simulhausen.harbor.judge import needs_judge
from simulhausen.harbor.paths import IMAGE_SCENARIO_PATH, TESTS_SCENARIO_PATH, VERIFIER_LOGS_DIR
from simulhausen.harbor.spec import load_scenarios
from simulhausen.harbor.targets import TARGET_ENV
from simulhausen.harbor.transcript import write_json, write_text
from simulhausen.http_models import helper_endpoint

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from simulhausen.harbor.judge import RewardMode, WarnReward
    from simulhausen.harbor.spec import ScenarioSpec

__all__ = [
    "DEFAULT_ENV",
    "DEFAULT_ORG",
    "DEFAULT_PIP",
    "EXPORT_MODES",
    "PYTHON_IMAGE",
    "UV_IMAGE",
    "UV_VERSION",
    "ExportMode",
    "ExportOptions",
    "default_simulhausen_spec",
    "export_tasks",
]

logger = logging.getLogger(__name__)

type ExportMode = Literal["agent", "verifier"]
EXPORT_MODES: Final[tuple[ExportMode, ...]] = ("agent", "verifier")

PYTHON_IMAGE: Final = "python:3.12-slim"
# Pinned, so a task builds the same image next year. The Harbor agents install the same uv
# into an image that has none.
UV_VERSION: Final = "0.12.21"
UV_IMAGE: Final = f"ghcr.io/astral-sh/uv:{UV_VERSION}"
TASK_SCHEMA_VERSION: Final = "1.4"
GENERATOR: Final = "simulhausen"

DEFAULT_ORG: Final = "simulhausen"
DEFAULT_ENV: Final[tuple[str, ...]] = ("OPENAI_API_KEY",)
_AGNO = "agno>=3.0,<4"
_HTTPX = "httpx>=0.27,<1"
DEFAULT_PIP: Final[tuple[str, ...]] = ("openai", _AGNO)
DEFAULT_AGENT_TIMEOUT_SEC: Final = 900.0
DEFAULT_VERIFIER_TIMEOUT_SEC: Final = 600.0
# Verifier mode plays the whole dialogue inside the verifier's time budget.
DEFAULT_RUN_VERIFIER_TIMEOUT_SEC: Final = 1800.0
BUILD_TIMEOUT_SEC: Final = 600.0
CPUS: Final = 1
MEMORY_MB: Final = 2048

# Variables passed through to the verifier when the host has them, empty otherwise
# (simulhausen treats an empty variable as unset).
_JUDGE_PASSTHROUGH: Final = ("SIMULHAUSEN_JUDGE_MODEL", "SIMULHAUSEN_MODEL")
_RUN_PASSTHROUGH: Final = (*_JUDGE_PASSTHROUGH, "SIMULHAUSEN_SIMULATOR_MODEL", TARGET_ENV)

_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ORG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_TOML_ESCAPES: Final = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}


@dataclass(frozen=True)
class ExportOptions:
    """What ``export`` renders; the defaults match the command line's."""

    output_dir: Path
    mode: ExportMode = "agent"
    # The Harbor task name is "<org>/<scenario id>".
    org: str = DEFAULT_ORG
    # pip requirement for simulhausen in the image; None: default_simulhausen_spec().
    simulhausen_spec: str | None = None
    # Extra requirements for the image, such as the model SDKs.
    pip: Sequence[str] = DEFAULT_PIP
    # Host variables the verifier gets, as NAME = "${NAME}".
    env: Sequence[str] = DEFAULT_ENV
    # Copied to environment/docker-compose.yaml: an agent-under-test sidecar bound to the task.
    compose: Path | None = None
    # None: the mode's default.
    agent_timeout: float | None = None
    verifier_timeout: float | None = None
    # Only these scenario ids; None: every scenario.
    ids: Sequence[str] | None = None
    overwrite: bool = False
    # Passed on to the judge in tests/test.sh.
    rewards: RewardMode = "binary"
    warn_reward: WarnReward = "skip"


def default_simulhausen_spec(*, option: str = "--simulhausen-spec") -> str:
    """The requirement that installs the simulhausen running here into a task image.

    ``export`` bakes it into the task image and the Harbor agents install it into an image
    without the CLI, so both run the code installed here. An install from a remote archive
    or a git repository (PEP 610's ``direct_url.json``) is repeated as such, a git one at
    its commit: its ``__version__`` is the last release, which may predate what it holds.
    Otherwise ``simulhausen==<this version>``, or plain ``simulhausen`` when this version is
    not on PyPI. ``option`` names the setting that pins another requirement, for the warnings.
    """
    fallback = "simulhausen" if "+" in __version__ else f"simulhausen=={__version__}"
    direct = _direct_url()
    if direct is None:
        if "+" in __version__:
            # A source tree ("0+unknown") or a local build: no such release to pin.
            logger.warning(
                "simulhausen %s is not a released version; the task image installs the latest release instead. "
                "Pass %s to pin one.",
                __version__,
                option,
            )
        return fallback
    url: str = direct["url"]
    vcs = direct.get("vcs_info")
    if urlsplit(url).scheme != "file":
        if isinstance(vcs, dict):
            if vcs.get("vcs") == "git" and isinstance(commit := vcs.get("commit_id"), str) and commit:
                return f"simulhausen @ git+{url.removeprefix('git+')}@{commit}"
        elif "archive_info" in direct:
            return f"simulhausen @ {url}"
    # A local directory, wheel or repository (an editable install of a checkout, for one) is out of a container's
    # reach, and uv takes no VCS but git.
    logger.warning(
        "simulhausen is installed from %s, which a task container cannot install from; the task image installs "
        "%s instead, which may lack what this install has. Pass %s to install the same code, e.g. a source "
        "archive or a git URL.",
        url,
        fallback,
        option,
    )
    return fallback


def _direct_url() -> dict[str, Any] | None:
    """PEP 610's record of where the simulhausen installed here came from; ``None`` for an index install."""
    try:
        text = distribution("simulhausen").read_text("direct_url.json")
        data = json.loads(text) if text else None
    except (PackageNotFoundError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("url"), str) else None


def _toml_string(value: str) -> str:
    escaped = "".join(
        _TOML_ESCAPES.get(char) or (f"\\u{ord(char):04x}" if ord(char) < 0x20 or ord(char) == 0x7F else char)
        for char in value
    )
    return f'"{escaped}"'


def _toml_strings(values: Sequence[str]) -> str:
    return "[" + ", ".join(_toml_string(value) for value in values) + "]"


def _timeouts(options: ExportOptions) -> tuple[float, float]:
    agent = DEFAULT_AGENT_TIMEOUT_SEC if options.agent_timeout is None else options.agent_timeout
    default_verifier = DEFAULT_RUN_VERIFIER_TIMEOUT_SEC if options.mode == "verifier" else DEFAULT_VERIFIER_TIMEOUT_SEC
    verifier = default_verifier if options.verifier_timeout is None else options.verifier_timeout
    return float(agent), float(verifier)


def _verifier_env(options: ExportOptions) -> list[tuple[str, str]]:
    names = list(dict.fromkeys(options.env))
    passthrough = _RUN_PASSTHROUGH if options.mode == "verifier" else _JUDGE_PASSTHROUGH
    return [(name, f"${{{name}}}") for name in names] + [
        (name, f"${{{name}:-}}") for name in passthrough if name not in names
    ]


def render_task_toml(spec: ScenarioSpec, options: ExportOptions) -> str:
    """``task.toml`` for ``spec`` (Harbor's TaskConfig, schema 1.4)."""
    agent_timeout, verifier_timeout = _timeouts(options)
    lines = [
        f"# Generated by simulhausen {__version__} from scenario {spec.id!r}. Edit the scenario file and export again.",
        f"schema_version = {_toml_string(TASK_SCHEMA_VERSION)}",
        "",
        "[task]",
        f"name = {_toml_string(f'{options.org}/{spec.id}')}",
        f"description = {_toml_string(spec.name)}",
        f"keywords = {_toml_strings(spec.tags)}",
        "",
        "[metadata]",
        f"generator = {_toml_string(GENERATOR)}",
        f"simulhausen_version = {_toml_string(__version__)}",
        f"scenario_id = {_toml_string(spec.id)}",
        f"mode = {_toml_string(options.mode)}",
        "",
        "[agent]",
        f"timeout_sec = {agent_timeout!r}",
        "",
        "[verifier]",
        f"timeout_sec = {verifier_timeout!r}",
        "",
        "[verifier.env]",
        *(f"{name} = {_toml_string(value)}" for name, value in _verifier_env(options)),
        "",
        "[environment]",
        f"build_timeout_sec = {BUILD_TIMEOUT_SEC!r}",
        f"cpus = {CPUS}",
        f"memory_mb = {MEMORY_MB}",
    ]
    return "\n".join(lines) + "\n"


def helper_packages(pip: Sequence[str], *models: str | None) -> list[str]:
    """Keep legacy images usable when a vendor SDK replaces the default pip list."""
    declared = [name for name in models if name]
    packages = list(pip)
    if not declared:
        return packages
    direct = all(helper_endpoint(name) is not None for name in declared)
    if direct and tuple(pip) == DEFAULT_PIP:
        packages = []
    package, requirement = ("httpx", _HTTPX) if direct else ("agno", _AGNO)
    if not any(re.match(rf"{package}(?![a-z0-9._-])", req, re.I) for req in packages):
        packages.append(requirement)
    return packages


def render_dockerfile(options: ExportOptions, simulhausen_spec: str, spec: ScenarioSpec) -> str:
    """``environment/Dockerfile``: Python, uv, simulhausen and the extra requirements."""
    simulated = spec.uses_simulator() or any(p.type == "simulated_user" for p in spec.participants.values())
    if not simulated and not needs_judge(spec):
        # A scripted Python target supplies its own dependencies. External targets use HTTP.
        packages = list(options.pip)
        if options.pip == DEFAULT_PIP:
            packages = [] if spec.target and spec.target.get("type") == "python" else [_HTTPX]
    else:
        packages = helper_packages(options.pip, spec.simulator_model, spec.judge_model)
    requirements = [simulhausen_spec, *packages]
    lines = [
        f"# Generated by simulhausen {__version__}: the task image, with simulhausen preinstalled.",
        f"FROM {PYTHON_IMAGE}",
        f"COPY --from={UV_IMAGE} /uv /uvx /bin/",
        "ENV PYTHONUNBUFFERED=1",
    ]
    if any("git+" in requirement for requirement in requirements):
        # uv needs the git executable for a git+ requirement, and the slim image has none.
        lines.append(
            "RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*"
        )
    lines.append(f"RUN uv pip install --system --no-cache {' '.join(shlex.quote(r) for r in requirements)}")
    if options.mode == "agent":
        lines.append(f"COPY scenario.json {IMAGE_SCENARIO_PATH}")
    return "\n".join(lines) + "\n"


def render_test_sh(options: ExportOptions) -> str:
    """``tests/test.sh``: the verifier, which must always get to write the reward."""
    if options.mode == "agent":
        purpose = "Grades the dialogue the agent phase recorded in /logs/agent/simulhausen/."
        command = ["simulhausen", "harbor", "judge", "--trial-recording"]
    else:
        purpose = "Plays the dialogue with the agent under test, then grades it (run with `harbor run -a nop`)."
        command = ["simulhausen", "harbor", "run"]
    command += ["--scenario", TESTS_SCENARIO_PATH, "--out", VERIFIER_LOGS_DIR]
    if options.rewards != "binary":
        command += ["--rewards", options.rewards]
    if options.warn_reward != "skip":
        command += ["--warn-reward", options.warn_reward]
    lines = [
        "#!/bin/bash",
        f"# Generated by simulhausen {__version__}. {purpose}",
        "# No `set -e`: whatever happens before, simulhausen must get to write reward.json.",
        f"mkdir -p {VERIFIER_LOGS_DIR}",
        "if ! command -v simulhausen >/dev/null; then",
        "  echo 'simulhausen: command not found in the task image. A release older than the Harbor CLI was' \\",
        "    'installed: export again with --simulhausen-spec pointing at a version that has it.' >&2",
        "  exit 1",
        "fi",
        shlex.join(command),
    ]
    return "\n".join(lines) + "\n"


def _validate(options: ExportOptions) -> None:
    if not _ORG.fullmatch(options.org) or ".." in options.org:
        raise ConfigError(
            f"--org {options.org!r}: use letters, digits, '.', '_' and '-', starting with a letter or a digit"
        )
    for name in options.env:
        if not _ENV_NAME.fullmatch(name):
            raise ConfigError(f"--env {name!r} is not an environment variable name")
    for requirement in [options.simulhausen_spec or "x", *options.pip]:
        if not requirement.strip() or any(ord(char) < 0x20 for char in requirement):
            raise ConfigError(f"{requirement!r} is not a usable pip requirement")
    for flag, value in (("--agent-timeout", options.agent_timeout), ("--verifier-timeout", options.verifier_timeout)):
        if value is not None and not (math.isfinite(value) and value > 0):
            raise ConfigError(f"{flag} must be a positive number of seconds, got {value}")
    if options.compose is not None and not options.compose.is_file():
        raise ConfigError(f"--compose {options.compose} is not a file")


def _generated_task(directory: Path) -> bool:
    """Whether ``directory`` holds a task this command generated (and may replace)."""
    try:
        config = tomllib.loads((directory / "task.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return config.get("metadata", {}).get("generator") == GENERATOR


def _select(scenario_files: Sequence[Path], ids: Sequence[str] | None) -> list[ScenarioSpec]:
    specs: list[ScenarioSpec] = []
    origin: dict[str, Path] = {}
    # Ids by their casefold: "Refund" and "refund" would share a task directory on a
    # case-insensitive file system (macOS, Windows).
    folded: dict[str, str] = {}
    for path in scenario_files:
        for spec in load_scenarios(path):
            if spec.id in origin:
                raise ConfigError(
                    f"scenario id {spec.id!r} is in both {origin[spec.id]} and {path}; task directories need unique ids"
                )
            if (other := folded.get(spec.id.casefold())) is not None:
                raise ConfigError(
                    f"scenario ids {other!r} ({origin[other]}) and {spec.id!r} ({path}) differ only in case; "
                    "task directories need ids that stay apart on case-insensitive file systems"
                )
            origin[spec.id] = path
            folded[spec.id.casefold()] = spec.id
            specs.append(spec)
    if ids is not None:
        unknown = [scenario_id for scenario_id in ids if scenario_id not in origin]
        if unknown:
            raise ConfigError(f"--ids {unknown} not found; the scenario ids are: {', '.join(origin)}")
        specs = [spec for spec in specs if spec.id in ids]
    for spec in specs:
        spec.require_gradable()
    return specs


def export_tasks(scenario_files: Sequence[Path], options: ExportOptions) -> list[Path]:
    """Render one Harbor task directory per scenario into ``options.output_dir``.

    Everything is checked before anything is written: the scenario files, the options,
    and that no task directory would be overwritten without ``overwrite`` (which only
    replaces directories this command generated). Returns the task directories.
    """
    _validate(options)
    specs = _select(scenario_files, options.ids)
    simulhausen_spec = options.simulhausen_spec or default_simulhausen_spec()
    for spec in specs:
        task_dir = options.output_dir / spec.id
        if task_dir.exists() and not options.overwrite:
            raise ConfigError(f"{task_dir} already exists; pass --overwrite to replace it")
        if task_dir.exists() and not _generated_task(task_dir):
            raise ConfigError(f"{task_dir} exists and was not generated by simulhausen; move it away first")
    written: list[Path] = []
    for spec in specs:
        task_dir = options.output_dir / spec.id
        if task_dir.exists():
            shutil.rmtree(task_dir)
        environment, tests = task_dir / "environment", task_dir / "tests"
        environment.mkdir(parents=True)
        tests.mkdir()
        write_text(task_dir / "task.toml", render_task_toml(spec, options))
        write_text(task_dir / "instruction.md", spec.description.rstrip() + "\n")
        write_text(environment / "Dockerfile", render_dockerfile(options, simulhausen_spec, spec))
        if options.mode == "agent":
            write_json(environment / "scenario.json", spec.for_agent_phase().to_json_dict())
        if options.compose is not None:
            shutil.copyfile(options.compose, environment / "docker-compose.yaml")
        write_json(tests / "scenario.json", spec.to_json_dict())
        test_sh = tests / "test.sh"
        write_text(test_sh, render_test_sh(options))
        test_sh.chmod(0o755)
        written.append(task_dir)
    return written
