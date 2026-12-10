"""Follow the committed JSON lines of one attempt, or display its last recorded state."""

from __future__ import annotations

import re
import sys
from contextlib import nullcontext
from dataclasses import dataclass, field
from time import monotonic, sleep, time
from typing import TYPE_CHECKING, Literal

from pydantic import AwareDatetime, BaseModel, Field
from rich.console import Console
from rich.live import Live
from rich.text import Text

if TYPE_CHECKING:
    import argparse
    from pathlib import Path
    from typing import BinaryIO


class _Event(BaseModel):
    # Only display operation metadata, even if an input file contains other fields.
    version: Literal[1]
    span_id: str
    parent_id: str | None
    kind: str
    name: str
    phase: Literal["started", "ended"]
    timestamp: AwareDatetime
    elapsed_s: float = Field(ge=0, allow_inf_nan=False)
    outcome: Literal["ok", "error", "cancelled"] | None = None
    verdict: Literal["pass", "fail", "warn"] | None = None
    check: int | None = None
    step: int | None = None
    trial: int | None = None
    turn: int | None = None
    boundary: str | None = None
    request_attempt: int | None = None


def _identifier(value: str) -> str:
    return value if re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}", value) else "[invalid label]"


@dataclass
class _Span:
    event: _Event
    children: list[_Span] = field(default_factory=list)
    end: _Event | None = None

    def row(self, depth: int, elapsed: float, idle: float | None) -> str:
        start = self.event
        if self.end is None:
            duration = elapsed - start.elapsed_s
            status = f"open {duration:.1f}s"
            if idle is not None:
                status = f"open ~{duration + idle:.1f}s ({duration:.1f}s observed)"
        else:
            mark = self.end.verdict.upper() if self.end.verdict and self.end.outcome == "ok" else self.end.outcome
            status = f"{mark} {self.end.elapsed_s - start.elapsed_s:.1f}s"
        fields = [
            f"{key}={value}" for key in ("trial", "step", "turn", "check") if (value := getattr(start, key)) is not None
        ]
        if start.request_attempt is not None:
            fields.append(f"request_attempt={start.request_attempt}")
        if start.boundary == "adapter":
            fields.append("[adapter boundary]")
        name = _identifier(start.name)
        if start.kind == "http" and re.fullmatch(r"POST [a-zA-Z/{}_]{1,75}", start.name):
            name = start.name
        label = f"{_identifier(start.kind)} {name}"
        return "  " * depth + " ".join((status, label, *fields))


class _Trace:
    def __init__(self) -> None:
        self.spans: dict[str, _Span] = {}
        self.root: _Span | None = None
        self.elapsed = 0.0
        self.last_event_clock = 0.0

    def add(self, event: _Event) -> None:
        if event.elapsed_s < self.elapsed:
            raise ValueError("elapsed time went backwards")
        if event.phase == "started":
            span = _Span(event)
            if event.span_id in self.spans:
                raise ValueError("duplicate span")
            if event.parent_id is None:
                if self.root is not None or event.kind != "attempt":
                    raise ValueError("expected one attempt root")
                self.root = span
            else:
                self.spans[event.parent_id].children.append(span)
            self.spans[event.span_id] = span
        else:
            span = self.spans[event.span_id]
            if span.end is not None or event.outcome is None:
                raise ValueError("invalid span end")
            span.end = event
        self.elapsed = event.elapsed_s
        # Include silence before the viewer attached, then tick using the reader's monotonic clock.
        self.last_event_clock = monotonic() - max(0.0, time() - event.timestamp.timestamp())

    def render(self, *, following: bool, partial: bool, height: int | None = None) -> Text:
        result = Text(no_wrap=height is not None, overflow="fold" if height is None else "ellipsis")
        if self.root is None:
            header = "Waiting for first event" if following else "No complete events"
        elif self.root.end:
            header = f"Attempt ended ({self.root.end.outcome})"
            if self.root.end.verdict:
                header = f"Scenario {self.root.end.verdict.upper()} · attempt ended"
        elif following:
            header = "Following attempt"
        else:
            header = "Last observed state (attempt end unrecorded)"
        result.append(header, style="bold")
        if partial:
            result.append(" · partial last line")
        idle = max(0.0, monotonic() - self.last_event_clock) if following else None
        stack = [(0, self.root)] if self.root else []
        rows = []
        while stack:
            depth, span = stack.pop()
            rows.append((depth, span))
            stack.extend((depth + 1, child) for child in reversed(span.children))
        if height is not None and len(rows) + 1 > height:
            # Keep active parents/calls visible when completed steps fill the screen.
            space = max(1, height - 2)
            open_ids = {span.event.span_id for _, span in rows if span.end is None}
            recent = sorted(self.spans.values(), key=lambda s: s.end.elapsed_s if s.end else 0, reverse=True)
            visible = open_ids | {s.event.span_id for s in recent[: max(0, space - len(open_ids))]}
            rows = [(depth, span) for depth, span in rows if span.event.span_id in visible][-space:]
            result.append(f" · showing {len(rows)}/{len(self.spans)} spans")
        for depth, span in rows:
            result.append("\n" + span.row(depth, self.elapsed, idle))
        return result


class _Reader:
    def __init__(self) -> None:
        self.trace = _Trace()
        self.pending = b""
        self.line = 0

    def poll(self, source: BinaryIO) -> None:
        for chunk in source:
            line = self.pending + chunk
            if not line.endswith(b"\n"):
                self.pending = line
                return
            self.pending = b""
            self.line += 1
            try:
                self.trace.add(_Event.model_validate_json(line))
            except (ValueError, KeyError) as exc:
                raise ValueError(f"invalid trace event on line {self.line}") from exc
            if self.trace.root and self.trace.root.end:
                return


def _watch(file: Path, *, once: bool, console: Console) -> int:
    reader = _Reader()
    live = (
        Live(console=console, auto_refresh=False, transient=True)
        if console.is_terminal and not console.is_dumb_terminal and not once
        else None
    )
    with file.open("rb") as source:
        try:
            with live if live else nullcontext():
                first = True
                while True:
                    previous = reader.line
                    reader.poll(source)
                    if once or (reader.trace.root and reader.trace.root.end):
                        break
                    if live or first or reader.line != previous:
                        frame = reader.trace.render(
                            following=True, partial=bool(reader.pending), height=console.height if live else None
                        )
                        if live:
                            live.update(frame, refresh=True)
                        else:
                            console.print(frame)
                    first = False
                    sleep(0.25)
        except KeyboardInterrupt:
            console.print("Watch interrupted.")
            console.print(reader.trace.render(following=False, partial=bool(reader.pending)))
            return 130
    console.print(reader.trace.render(following=False, partial=bool(reader.pending)))
    return 0


def watch_command(args: argparse.Namespace) -> int:
    """Argparse handler for `watch FILE [--once]`."""
    try:
        return _watch(args.file, once=args.once, console=Console())
    except (OSError, ValueError) as exc:
        detail = exc.strerror if isinstance(exc, OSError) else str(exc)
        print(f"simulhausen: {detail}", file=sys.stderr)
        return 1
