"""Developer-owned fixtures and background jobs for one scenario attempt."""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import time
from copy import deepcopy
from dataclasses import dataclass, field
from random import Random
from secrets import randbits
from typing import TYPE_CHECKING, Literal, cast

from simulhausen.events import _span
from simulhausen.exceptions import SimulationHarnessError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from pydantic import JsonValue

    from simulhausen.types import AgentAdapter

__all__ = ["AttemptWorld", "Job", "JobStatus", "WorldRegistry"]

type _Operation[T] = T | Awaitable[T]
type _Params = dict[str, JsonValue]
type JobStatus = Literal["pending", "completed", "failed"]


@dataclass(frozen=True)
class Job:
    """Start a registered job, check its health and state, and collect its result."""

    start: Callable[[_Params], _Operation[object]]
    status: Callable[[object], _Operation[JobStatus]]
    collect: Callable[[object], _Operation[JsonValue]]


@dataclass
class WorldRegistry:
    """Registrations built afresh by a developer-owned world factory.

    Callbacks may close over resources local to that factory call. Use async
    callbacks for I/O so the operation deadline can cancel it. Generators and
    synchronous fixture operations must return promptly.
    """

    generators: Mapping[str, Callable[[Random, _Params], JsonValue]] = field(default_factory=dict)
    mutations: Mapping[str, Callable[[_Params], _Operation[None]]] = field(default_factory=dict)
    observations: Mapping[str, Callable[[], _Operation[JsonValue]]] = field(default_factory=dict)
    jobs: Mapping[str, Job] = field(default_factory=dict)
    participants: Mapping[str, AgentAdapter] = field(default_factory=dict)
    initialize: Callable[[_Params], _Operation[None]] | None = None
    advance: Callable[[float], _Operation[JsonValue]] | None = None
    operation_timeout: float = 5.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.operation_timeout) or self.operation_timeout <= 0:
            raise ValueError("world operation_timeout must be finite and positive")


@dataclass
class _StartedJob:
    registration: Job
    handle: object
    status: JobStatus = "pending"


class JobWaitError(RuntimeError):
    """A registered job reported product failure or was still pending at the deadline."""

    def __init__(self, status: Literal["pending", "failed"], message: str) -> None:
        super().__init__(message)
        self.status = status


def _json(value: JsonValue) -> JsonValue:
    return json.loads(json.dumps(value, allow_nan=False))


class AttemptWorld:
    """A fresh registry, retained generated inputs, and jobs started in this attempt."""

    def __init__(self, registry: WorldRegistry) -> None:
        self.registry = registry
        self.seed: int | None = None
        self._inputs: _Params = {}
        self._jobs: dict[str, _StartedJob] = {}

    @property
    def generated_inputs(self) -> _Params:
        return deepcopy(self._inputs)

    async def _invoke[T](self, kind: str, name: str, action: Callable[[], _Operation[T]], **event: object) -> T:
        try:
            with _span(kind, name, **{"boundary": "fixture", **event}):
                async with asyncio.timeout(self.registry.operation_timeout):
                    result = action()
                    return await result if inspect.isawaitable(result) else result
        except Exception as exc:
            raise SimulationHarnessError(f"{kind} {name!r}: {type(exc).__name__}: {exc}") from exc

    async def initialize(
        self,
        seed: int | None,
        generators: Mapping[str, tuple[str, _Params]],
        *,
        replay: tuple[int | None, _Params] | None = None,
    ) -> None:
        """Create new inputs or restore the exact retained JSON before any target input."""
        if replay is not None:
            self.seed, self._inputs = replay[0], deepcopy(replay[1])
            if set(self._inputs) != set(generators):
                raise SimulationHarnessError("replay inputs do not match the scenario's generator output names")
            if generators and self.seed is None:
                raise SimulationHarnessError("the source attempt has no retained generation seed")
        else:
            try:
                self.seed = randbits(53) if seed is None and generators else seed
                random = Random(self.seed)
                for output, (name, params) in generators.items():
                    with _span("generator", name, boundary="fixture"):
                        self._inputs[output] = _json(self.registry.generators[name](random, deepcopy(params)))
            except Exception as exc:
                raise SimulationHarnessError(f"world generation failed: {type(exc).__name__}: {exc}") from exc
        if initialize := self.registry.initialize:
            await self._invoke("world", "initialize", lambda: initialize(self.generated_inputs))

    async def read_snapshot(self, reader: str, adapter: AgentAdapter, *, step: int | None = None) -> JsonValue:
        event = {"step": step} if step is not None else {}
        if observation := self.registry.observations.get(reader):
            return await self._invoke("snapshot", "read", observation, **event)

        def read() -> _Operation[JsonValue]:
            return adapter.read_snapshot(reader)

        return await self._invoke("snapshot", "read", read, boundary="adapter", **event)

    async def mutate(self, name: str, params: _Params) -> None:
        await self._invoke("mutation", name, lambda: self.registry.mutations[name](deepcopy(params)))

    async def advance(self, seconds: float) -> JsonValue:
        advance = self.registry.advance
        if advance is None:
            raise SimulationHarnessError("the world has no registered virtual clock")
        return await self._invoke("clock", "advance", lambda: advance(seconds))

    async def start_job(self, name: str, job: str, params: _Params) -> None:
        if name in self._jobs:
            raise SimulationHarnessError(f"job {name!r} already started")
        if job not in self.registry.jobs:
            raise SimulationHarnessError(f"job registration {job!r} is unavailable")
        registration = self.registry.jobs[job]
        handle = await self._invoke("job_start", name, lambda: registration.start(deepcopy(params)))
        self._jobs[name] = _StartedJob(registration, handle)

    async def wait_job(self, name: str, duration: float, poll_interval: float) -> None:
        job = self._jobs[name]
        deadline = time.monotonic() + duration

        def read() -> _Operation[JobStatus]:
            return job.registration.status(job.handle)

        while True:
            status = await self._invoke("job_status", name, read)
            if status not in ("pending", "completed", "failed"):
                raise SimulationHarnessError(f"job {name!r} returned invalid status {status!r}")
            job.status = cast("JobStatus", status)
            if status == "failed":
                raise JobWaitError("failed", f"job {name!r} reported failure")
            remaining = deadline - time.monotonic()
            if status == "completed":
                return
            if remaining <= 0:
                raise JobWaitError("pending", f"job {name!r} was healthy and still pending after {duration:g}s")
            await asyncio.sleep(min(remaining, poll_interval))

    async def collect_job(self, name: str) -> JsonValue:
        job = self._jobs[name]
        if job.status != "completed":
            raise SimulationHarnessError(f"job {name!r} is not ready to collect")
        return await self._invoke("job_collect", name, lambda: job.registration.collect(job.handle))
