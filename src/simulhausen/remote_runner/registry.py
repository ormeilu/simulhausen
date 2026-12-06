from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


def env_names(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(name, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in value
    ):
        raise ValueError("environment passthrough must be an array of variable names")
    return tuple(value)


def child_environment(
    passthrough: tuple[str, ...], sensitive_names: set[str], runner_token: str | None
) -> dict[str, str]:
    """Build the child environment exclusively from trusted names, excluding the runner credential."""
    names = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", *passthrough}
    denied = {"simulhausen_runner_token", *(name.casefold() for name in sensitive_names)}
    tokens = {value for key, value in os.environ.items() if key.casefold() in denied and value}
    if runner_token:
        tokens.add(runner_token)
    return {
        name: value
        for name in names
        if name.casefold() not in denied
        and (value := os.environ.get(name)) is not None
        and not any(token in value for token in tokens)
    }


@dataclass(frozen=True)
class Suite:
    command: tuple[str, ...]
    cwd: Path
    env_passthrough: tuple[str, ...] = ()


@dataclass(frozen=True)
class EnvironmentRegistry:
    name: str
    backend: Literal["local", "harbor"]
    root: Path
    targets: dict[str, dict[str, Any]] = field(default_factory=dict)
    suites: dict[str, Suite] = field(default_factory=dict)
    judges: dict[str, str] = field(default_factory=dict)
    harbor: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_file(cls, path: Path, environment: str) -> EnvironmentRegistry:
        data = tomllib.loads(path.read_text())
        environments = data.get("environments", {})
        selected = environments.get(environment)
        if not isinstance(selected, dict):
            raise TypeError(f"environment {environment!r} is not registered in {path}")
        backend = selected.get("backend", "local")
        if backend not in ("local", "harbor"):
            raise ValueError(f"environment {environment!r} has unsupported backend {backend!r}")
        targets = selected.get("targets", {})
        if not isinstance(targets, dict) or not all(isinstance(value, dict) for value in targets.values()):
            raise ValueError("targets must be tables of developer-owned target settings")
        suites: dict[str, Suite] = {}
        for name, value in selected.get("suites", {}).items():
            command = value.get("command")
            if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
                raise ValueError(f"suite {name!r} needs a non-empty command array")
            cwd = Path(value.get("cwd", "."))
            if not cwd.is_absolute():
                cwd = (path.parent / cwd).resolve()
            passthrough = env_names(value.get("env_passthrough", []))
            suites[name] = Suite(tuple(command), cwd, passthrough)
        judges: dict[str, str] = {}
        for alias, value in selected.get("judges", {}).items():
            model = value.get("model") if isinstance(value, dict) else None
            if not isinstance(model, str) or not model:
                raise ValueError(f"judge {alias!r} needs a developer-owned model string")
            judges[alias] = model
        harbor = selected.get("harbor", {})
        if not isinstance(harbor, dict):
            raise TypeError("harbor settings must be a table")
        env_names(harbor.get("env_passthrough", []))
        env_names(harbor.get("env", []))
        return cls(environment, backend, path.parent.resolve(), dict(targets), suites, judges, dict(harbor))

    def judge_model(self, inputs: object) -> tuple[str | None, str | None]:
        alias = inputs.get("judge_alias") if isinstance(inputs, dict) else None
        if alias is None:
            return None, None
        if not isinstance(alias, str) or alias not in self.judges:
            raise ValueError(f"judge alias {alias!r} is not registered in environment {self.name!r}")
        return alias, self.judges[alias]

    def target(self, selection: object) -> tuple[dict[str, Any], dict[str, Any]]:
        if (
            not isinstance(selection, dict)
            or selection.get("type") != "registered"
            or set(selection) != {"type", "name"}
        ):
            raise ValueError('scenario target must be exactly {type = "registered", name = "<registered name>"}')
        name = selection.get("name")
        if not isinstance(name, str) or name not in self.targets:
            raise ValueError(f"target {name!r} is not registered in environment {self.name!r}")
        config = dict(self.targets[name])
        resolution = {
            "name": name,
            "sha256": hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        }
        contract = config.pop("repeat_contract", None)
        snapshot = config.pop("repeat_initial_snapshot", None)
        reader = config.pop("repeat_initial_reader", snapshot)
        if contract is not None or snapshot is not None:
            if not isinstance(contract, str) or not contract or not isinstance(snapshot, str) or not snapshot:
                raise ValueError("repeat_contract and repeat_initial_snapshot must both be non-empty strings")
            resolution["repeat"] = {"contract": contract, "initial_snapshot": snapshot, "initial_reader": reader}
        return config, resolution
