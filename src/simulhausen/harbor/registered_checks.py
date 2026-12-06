"""Resolve deterministic check aliases from packages installed by the verifier operator."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from importlib.metadata import entry_points
from inspect import iscoroutine
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from importlib.metadata import EntryPoint

    from simulhausen.harbor.spec import RegisteredCheck
    from simulhausen.harbor.transcript import WorldSnapshot
    from simulhausen.types import ScenarioState


@dataclass(frozen=True)
class RegisteredCheckProvider:
    distribution: str | None
    version: str | None
    entry_point: str


@dataclass(frozen=True)
class RegisteredCheckResult:
    passed: bool | None
    provider: RegisteredCheckProvider | None
    reasoning: str | None = None


def _entry_point(alias: str) -> tuple[EntryPoint | None, str | None]:
    try:
        providers = tuple(entry_points(group="simulhausen.checks", name=alias))
    except Exception as exc:  # noqa: BLE001 - malformed package metadata affects one check
        return None, f"Could not read the installed check registry ({type(exc).__name__})."
    if not providers:
        return None, f"No installed check provides alias {alias!r}."
    if len(providers) > 1:
        return None, f"Multiple installed checks provide alias {alias!r}."
    return providers[0], None


def _provider(entry: EntryPoint) -> RegisteredCheckProvider:
    dist = entry.dist
    try:
        name, version = (dist.name, dist.version) if dist is not None else (None, None)
    except Exception:  # noqa: BLE001 - malformed identity metadata need not prevent checking
        name, version = None, None
    return RegisteredCheckProvider(name, version, entry.value)


def provider_for(alias: str) -> RegisteredCheckProvider | None:
    """Identify a uniquely registered provider from metadata without importing its check."""
    entry, _ = _entry_point(alias)
    return _provider(entry) if entry is not None else None


def evaluate_registered(
    check: RegisteredCheck,
    state: Callable[[], ScenarioState],
    snapshot: WorldSnapshot | None,
) -> RegisteredCheckResult:
    entry, problem = _entry_point(check.check)
    if entry is None:
        return RegisteredCheckResult(None, None, problem)
    provider = _provider(entry)
    if check.snapshot is not None and snapshot is None:
        return RegisteredCheckResult(None, provider, f"Capture {check.snapshot!r} is unavailable at this check.")

    try:
        handler = entry.load()
        value = handler(
            state(),
            params=deepcopy(check.params),
            snapshot=snapshot.model_copy(deep=True) if snapshot is not None else None,
        )
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - isolate an installed check's failure from other verdicts
        return RegisteredCheckResult(None, provider, f"Registered check raised {type(exc).__name__}.")
    if iscoroutine(value):
        value.close()
    if isinstance(value, bool):
        return RegisteredCheckResult(value, provider)
    if value is None:
        return RegisteredCheckResult(None, provider, "Registered check could not establish a verdict.")
    return RegisteredCheckResult(None, provider, "Registered check must return bool or None.")
