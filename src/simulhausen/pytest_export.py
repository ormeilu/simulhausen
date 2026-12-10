"""Private state for projecting a pytest session's configured evidence exports."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Final

import pytest

from simulhausen.evidence_export import EvidenceExportError
from simulhausen.harbor.evidence_export import _capture_attempt, _observe_attempt, _publish_attempt

if TYPE_CHECKING:
    from collections.abc import Generator
    from io import BytesIO

    from simulhausen.evidence_export import EvidenceExportPolicy
    from simulhausen.harbor.judge import Judgement

EXPORT = pytest.StashKey["ExportSession"]()
WORKER_EXPORT_KEY = "simulhausen_evidence_export"
REPORT_OPTIONS: Final = ("--sim-report-md", "--sim-report-comment", "--sim-report")
_MAX_STAGED_BYTES: Final = 32 * 1024 * 1024


def check_destinations(config: pytest.Config) -> None:
    """Require fresh outputs, keeping any existing files intact."""
    root: Path | None = config.getoption("--sim-artifacts")
    if root is not None and (root.is_symlink() or (root.exists() and (not root.is_dir() or any(root.iterdir())))):
        raise EvidenceExportError("--sim-artifacts requires a fresh or empty directory with an export policy")
    destinations = [Path(target) for option in REPORT_OPTIONS if (target := config.getoption(option))]
    if any(path.exists() or path.is_symlink() for path in destinations):
        raise EvidenceExportError("export policy report destinations must not exist")
    resolved = {path.resolve() for path in destinations}
    if len(resolved) != len(destinations) or (root is not None and root.resolve() in resolved):
        raise EvidenceExportError("export policy destinations must be distinct")


def publish_report(path: Path, content: str) -> None:
    """Publish a complete file and fail if another writer already claimed its name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", newline="\n") as staged:
        staged.write(content)
        staged.flush()
        os.link(staged.name, path)


class ExportSession:
    def __init__(self, policy: EvidenceExportPolicy, *, worker_limit: int = _MAX_STAGED_BYTES) -> None:
        self.redactor = policy._redactor()
        self.staged: list[tuple[str, bytes]] = []
        self._size = 0
        self._limit = worker_limit
        self.incomplete = False

    def worker_budget(self, count: int) -> int:
        return self._limit // max(count, 1)

    @contextmanager
    def capture(self) -> Generator[None]:
        # A cancelled or failed attempt might have registered a raw result before
        # its snapshots and events were inspected. Never export such a session.
        completed = False
        try:
            yield
            completed = True
        finally:
            self.incomplete |= not completed

    def stage(self, judgement: Judgement, output: Path | None, events: dict[str, BytesIO]) -> None:
        decoded = {stream: [json.loads(line) for line in raw.getvalue().splitlines()] for stream, raw in events.items()}
        captured = _capture_attempt(judgement, decoded)
        _observe_attempt(self.redactor, captured)
        if output is not None:
            data = json.dumps(captured, separators=(",", ":"), ensure_ascii=False).encode()
            self.add_staged([(str(output), data)])

    def add_staged(self, attempts: list[tuple[str, bytes]]) -> None:
        self._size += sum(len(path) + len(data) for path, data in attempts)
        if self._size > self._limit:
            raise EvidenceExportError("pytest attempt capture exceeds the 32 MiB session export limit")
        self.staged.extend(attempts)

    def publish(self, *, locale: str) -> None:
        for directory, data in self.staged:
            _publish_attempt(Path(directory), json.loads(data), self.redactor, locale=locale)
