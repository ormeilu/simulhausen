"""Append-only local operation events. Each JSON line is committed before the observed call continues."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from contextlib import AbstractContextManager, contextmanager, nullcontext, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Literal, LiteralString

from simulhausen.exceptions import SimulationHarnessError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from typing import BinaryIO

    from simulhausen.types import ScenarioStatus

__all__ = ["event_span", "event_streams"]


@dataclass(frozen=True)
class _Settings:
    directory: Path | None
    on_open: Callable[[Path], None] | None
    capture: dict[str, BytesIO] | None = None


_settings: ContextVar[_Settings | None] = ContextVar("sim_event_settings", default=None)


@contextmanager
def event_streams(directory: str | Path, *, on_open: Callable[[Path], None] | None = None) -> Generator[None]:
    """Record each attempt in a new private JSONL file. Notify the caller after its first event is durable."""
    token = _settings.set(_Settings(Path(directory), on_open))
    try:
        yield
    finally:
        _settings.reset(token)


@contextmanager
def _capture_event_streams() -> Generator[dict[str, BytesIO]]:
    """Keep raw events off disk while the attempt's export policy discovers private values."""
    streams: dict[str, BytesIO] = {}
    token = _settings.set(_Settings(None, None, streams))
    try:
        yield streams
    finally:
        _settings.reset(token)


class _EventFileError(SimulationHarnessError):
    """The requested local event file could not be created or committed."""


class _Stream:
    def __init__(self, sink: BinaryIO, stream_id: str, attempt_id: str) -> None:
        self.sink = sink
        self.stream_id = stream_id
        self.attempt_id = attempt_id
        self.started = time.monotonic()
        self.lock = Lock()
        self.finished = False

    def write(self, span: dict[str, object], phase: str, outcome: str | None = None) -> None:
        # asyncio.to_thread propagates the context; threads can report sibling operations concurrently.
        with self.lock:
            if self.finished or self.sink.closed:
                return
            event = {
                "version": 1,
                "stream_id": self.stream_id,
                "attempt_id": self.attempt_id,
                "timestamp": datetime.now(UTC).isoformat(),
                "elapsed_s": time.monotonic() - self.started,
                "phase": phase,
                **span,
            }
            if outcome:
                event["outcome"] = outcome
            data = (json.dumps(event, separators=(",", ":")) + "\n").encode()
            in_memory = isinstance(self.sink, BytesIO)
            if in_memory and self.sink.tell() + len(data) > 1024 * 1024:
                raise _EventFileError("event capture exceeds the 1 MiB export limit")
            try:
                self.sink.write(data)
                if not in_memory:
                    self.sink.flush()
                    os.fsync(self.sink.fileno())
            except OSError as exc:
                raise _EventFileError("could not write the local event stream") from exc
            # Work detached by an adapter may outlive the scenario, including in another thread.
            if span["parent_id"] is None and phase == "ended":
                self.finished = True


_stream: ContextVar[_Stream | None] = ContextVar("sim_event_stream", default=None)
_parent: ContextVar[str | None] = ContextVar("sim_event_parent", default=None)
_verdict: ContextVar[ScenarioStatus | None] = ContextVar("sim_event_verdict", default=None)
_noop = nullcontext()


def _set_verdict(status: ScenarioStatus) -> None:
    """Attach the known product verdict to the current operation's end."""
    if _stream.get() is not None:
        _verdict.set(status)


@contextmanager
def _record(stream: _Stream, metadata: dict[str, object]) -> Generator[None]:
    span_id = str(uuid.uuid4())
    span = {"span_id": span_id, "parent_id": _parent.get(), **metadata}
    stream.write(span, "started")
    token = _parent.set(span_id)
    verdict_token = _verdict.set(None)
    outcome = "ok"
    try:
        yield
    except (asyncio.CancelledError, KeyboardInterrupt):
        outcome = "cancelled"
        raise
    except BaseException:
        outcome = "error"
        raise
    finally:
        if verdict := _verdict.get():
            span["verdict"] = verdict.value
        _verdict.reset(verdict_token)
        _parent.reset(token)
        stream.write(span, "ended", outcome)


def _span(kind: str, name: str, **fields: object) -> AbstractContextManager[None]:
    stream = _stream.get()
    if stream is None:
        return _noop
    return _record(stream, {"kind": kind, "name": name, **fields})


def event_span(kind: Literal["model", "tool"], name: LiteralString) -> AbstractContextManager[None]:
    """Wrap an actual nested operation with a static public label, e.g. `with event_span("tool", "lookup"):`.

    Only supply a developer-chosen identifier. Arguments, results, model configuration and exception text
    do not belong in labels. Outside a recorded attempt this context manager is a no-op.
    """
    if _stream.get() is None:
        return _noop
    if kind not in ("model", "tool") or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}", name):
        raise ValueError("use a model or tool span with a static identifier of 1 to 80 characters")
    return _span(kind, name)


def _attempt_id() -> str | None:
    stream = _stream.get()
    return stream.attempt_id if stream else None


def _event_sink(path: Path | None, stream_id: str, capture: dict[str, BytesIO] | None) -> BinaryIO:
    if path is None:
        assert capture is not None
        if len(capture) >= 8:
            raise _EventFileError("event capture exceeds the eight stream export limit")
        sink = BytesIO()
        capture[stream_id] = sink
        return sink
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path / f"{stream_id}.jsonl", os.O_CREAT | os.O_EXCL | os.O_APPEND | os.O_WRONLY, 0o600)
    except OSError as exc:
        raise _EventFileError(f"could not create a local event stream in {path}") from exc
    return os.fdopen(fd, "wb")


@contextmanager
def _attempt(
    name: str, directory: str | Path | None = None, *, trial: int | None = None, source_id: str | None = None
) -> Generator[None]:
    settings = _settings.get()
    path = Path(directory) if directory is not None else settings.directory if settings else None
    capture = settings.capture if settings else None
    if path is None and capture is None:
        # A nested SDK call without recording must not borrow its caller's identity.
        token = _stream.set(None)
        try:
            yield
        finally:
            _stream.reset(token)
        return
    stream_id = str(uuid.uuid4())
    # A standalone verifier may read an untrusted transcript. Only a UUID is a correlation ID.
    attempt_id = stream_id
    if source_id:
        with suppress(ValueError):
            attempt_id = str(uuid.UUID(source_id))
    event_sink = _event_sink(path, stream_id, capture)
    with nullcontext(event_sink) if path is None else event_sink as sink:
        stream = _Stream(sink, stream_id, attempt_id)
        stream_token = _stream.set(stream)
        parent_token = _parent.set(None)
        try:
            with _span("attempt", name, **({"trial": trial} if trial is not None else {})):
                if path is not None and settings and settings.on_open:
                    settings.on_open(path / f"{stream_id}.jsonl")
                yield
        finally:
            _parent.reset(parent_token)
            _stream.reset(stream_token)
            with stream.lock:
                stream.finished = True
