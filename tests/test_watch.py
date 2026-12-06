"""Model-free coverage of live and archived operation event files."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from simulhausen import watch
from simulhausen.cli import main
from simulhausen.events import _attempt, _span, event_span

_EPOCH = datetime(2026, 1, 1, tzinfo=UTC).timestamp()


def test_watch_shows_failed_check_even_when_verifier_completed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "graded.jsonl"
    path.write_bytes(
        _line("root", None, "attempt", "run", 0)
        + _line("check", "root", "check", "snapshot_equals", 1, check=3)
        + _line("check", "root", "check", "snapshot_equals", 2, outcome="ok", verdict="fail")
        + _line("root", None, "attempt", "run", 3, outcome="ok", verdict="fail")
    )
    assert main(["watch", str(path), "--once"]) == 0
    observed = capsys.readouterr().out
    assert "Scenario FAIL" in observed
    assert "FAIL 1.0s check snapshot_equals check=3" in observed


def _line(
    span: str, parent: str | None, kind: str, name: str, elapsed: float, *, outcome: str | None = None, **fields: object
) -> bytes:
    event = {
        "version": 1,
        "attempt_id": "attempt",
        "stream_id": "stream",
        "span_id": span,
        "parent_id": parent,
        "kind": kind,
        "name": name,
        "elapsed_s": elapsed,
        "timestamp": datetime.fromtimestamp(_EPOCH + elapsed, UTC).isoformat(),
        "phase": "ended" if outcome else "started",
        "outcome": outcome,
        **fields,
    }
    return (json.dumps(event) + "\n").encode()


def test_completed_writer_tree_and_adapter_boundary(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with (
        _attempt("run", tmp_path, trial=2),
        _span("step", "agent", step=3),
        _span("target", "call", boundary="adapter", turn=1),
        event_span("model", "planner"),
        event_span("tool", "inventory"),
    ):
        pass
    (path,) = tmp_path.glob("*.jsonl")
    assert main(["watch", str(path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Attempt ended (ok)"
    assert len(lines) == 6
    for depth, (row, label) in enumerate(
        zip(
            lines[1:],
            [
                "attempt run trial=2",
                "step agent step=3",
                "target call turn=1 [adapter boundary]",
                "model planner",
                "tool inventory",
            ],
            strict=True,
        )
    ):
        assert row.startswith("  " * depth + "ok ")
        assert row.endswith(label)


def test_archive_keeps_open_calls_at_last_observation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "killed.jsonl"
    path.write_bytes(
        _line("root", None, "attempt", "run", 0)
        + _line("target", "root", "target", "call", 2, boundary="adapter")
        + _line("query", "target", "tool", "query", 3)
        + _line("query", "target", "tool", "query", 3.5, outcome="error")
        + b'{"span_id":"root","phase":"ended"'
    )
    assert main(["watch", str(path), "--once"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Last observed state (attempt end unrecorded) · partial last line",
        "open 3.5s attempt run",
        "  open 1.5s target call [adapter boundary]",
        "    error 0.5s tool query",
    ]


def test_follow_refreshes_during_silence_and_reads_split_event_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "live.jsonl"
    end = _line("root", None, "attempt", "run", 6, outcome="cancelled")
    path.write_bytes(_line("root", None, "attempt", "run", 0) + end[:12])
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.delenv("TTY_INTERACTIVE", raising=False)
    output = StringIO()
    console = Console(file=output, force_terminal=True, color_system=None, width=100)
    now = 5.0
    monkeypatch.setattr(watch, "time", lambda: _EPOCH + now)
    monkeypatch.setattr(watch, "monotonic", lambda: now)
    frames = []

    def advance(_interval: float) -> None:
        nonlocal now
        frames.append(output.getvalue())
        now += 1
        if len(frames) == 2:
            with path.open("ab") as writer:
                writer.write(end[12:] + b"ignored after root ended\n")
        assert len(frames) <= 2

    monkeypatch.setattr(watch, "sleep", advance)
    assert watch._watch(path, once=False, console=console) == 0
    assert "open ~5.0s (0.0s observed)" in frames[0]
    assert "open ~6.0s (0.0s observed)" in frames[1]
    assert "partial last line" in frames[0]
    assert "Attempt ended (cancelled)" in output.getvalue()
    assert "cancelled 6.0s attempt run" in output.getvalue()


def test_live_keeps_active_child_visible_in_small_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "long.jsonl"
    stream = _line("root", None, "attempt", "run", 0) + _line("child", "root", "tool", "slow", 1)
    for i in range(2, 12):
        stream += _line(str(i), "root", "tool", f"fast{i}", i)
        stream += _line(str(i), "root", "tool", f"fast{i}", i + 0.5, outcome="ok")
    path.write_bytes(stream)
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.delenv("TTY_INTERACTIVE", raising=False)
    output = StringIO()
    console = Console(file=output, force_terminal=True, color_system=None, width=100, height=5)

    def interrupt(_interval: float) -> None:
        assert "showing 3/12 spans" in output.getvalue()
        assert "tool slow" in output.getvalue()
        assert "tool fast11" in output.getvalue()
        assert "tool fast10" not in output.getvalue()
        raise KeyboardInterrupt

    monkeypatch.setattr(watch, "sleep", interrupt)
    assert watch._watch(path, once=False, console=console) == 130
    assert "Watch interrupted." in output.getvalue()
    assert "open 10.5s tool slow" in output.getvalue()


def test_unknown_fields_and_control_sequences_are_not_shown(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "untrusted.jsonl"
    path.write_bytes(
        _line("root", None, "attempt", "run", 0, payload={"text": "PRIVATE"})
        + _line("child", "root", "tool", "lookup\x1b]8;;PRIVATE\n", 1, arguments="PRIVATE", boundary="PRIVATE")
    )
    assert main(["watch", str(path), "--once"]) == 0
    out = capsys.readouterr().out
    assert "tool [invalid label]" in out
    assert "\x1b" not in out
    assert "PRIVATE" not in out


def test_bad_event_reports_line_without_echoing_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "broken.jsonl"
    path.write_bytes(_line("root", None, "attempt", "run", 0) + b"PRIVATE\n")
    assert main(["watch", str(path), "--once"]) == 1
    assert capsys.readouterr().err == "simulhausen: invalid trace event on line 2\n"


def test_missing_file_returns_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["watch", str(tmp_path / "absent"), "--once"]) == 1
    assert capsys.readouterr().err.startswith("simulhausen:")
