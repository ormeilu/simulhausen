from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from simulhausen.remote_runner.models import ClaimedJob, ExecutionResult, json_bytes
from simulhausen.remote_runner.registry import child_environment

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


class SpoolBusy(RuntimeError):
    """Another live worker holds this spool's lock."""


class DurableStore:
    def __init__(self, directory: Path) -> None:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = directory.resolve()
        self.db = sqlite3.connect(directory / "runner.sqlite3")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                claim TEXT NOT NULL,
                scenario BLOB NOT NULL,
                finish TEXT
            );
            CREATE TABLE IF NOT EXISTS events (
                job_id TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                offset INTEGER NOT NULL,
                event TEXT NOT NULL,
                delivered INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (job_id, stream_id, offset)
            );
            CREATE INDEX IF NOT EXISTS pending_events ON events(job_id, stream_id, offset) WHERE delivered = 0;
            CREATE TABLE IF NOT EXISTS artifacts (
                job_id TEXT NOT NULL,
                name TEXT NOT NULL,
                content BLOB NOT NULL,
                delivered INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (job_id, name)
            );
            """
        )
        self.db.commit()

    @contextmanager
    def worker_lock(self) -> Generator[None]:
        # File descriptions, unlike PIDs, cannot be confused by PID reuse after a restart.
        try:
            import fcntl
        except ImportError:
            raise RuntimeError("remote runner requires POSIX file locking for its local spool") from None
        with (self.directory / "worker.lock").open("a+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SpoolBusy("another runner process owns this spool") from None
            yield

    def close(self) -> None:
        self.db.close()

    def claim_request_id(self) -> str | None:
        row = self.db.execute("SELECT value FROM metadata WHERE key = 'claim_request_id'").fetchone()
        return None if row is None else str(row[0])

    def set_claim_request_id(self, value: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO metadata(key, value) VALUES ('claim_request_id', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (value,),
            )

    def add_job(self, claim: dict[str, Any]) -> ClaimedJob:
        job = ClaimedJob(claim)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO jobs(job_id, claim, scenario) VALUES (?, ?, ?)",
                (job.job_id, json.dumps(claim), job.scenario_bytes),
            )
            row = self.db.execute("SELECT claim FROM jobs WHERE job_id = ?", (job.job_id,)).fetchone()
        stored = json.loads(row[0])
        if stored != claim:
            raise ValueError(f"claim replay for {job.job_id} conflicts with the durable job")
        return ClaimedJob(stored)

    def job(self, job_id: str) -> ClaimedJob:
        row = self.db.execute("SELECT claim FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return ClaimedJob(json.loads(row[0]))

    def jobs(self) -> list[ClaimedJob]:
        rows = self.db.execute("SELECT claim FROM jobs ORDER BY rowid").fetchall()
        return [ClaimedJob(json.loads(row[0])) for row in rows]

    def interrupted_jobs(self) -> list[str]:
        return [row[0] for row in self.db.execute("SELECT job_id FROM jobs WHERE finish IS NULL")]

    def emit(self, job_id: str, stream_id: str, event: dict[str, Any]) -> None:
        if not stream_id:
            raise ValueError("stream_id must not be empty")
        with self.db:
            row = self.db.execute(
                "SELECT COALESCE(MAX(offset), -1) + 1 FROM events WHERE job_id = ? AND stream_id = ?",
                (job_id, stream_id),
            ).fetchone()
            self.db.execute(
                "INSERT INTO events(job_id, stream_id, offset, event) VALUES (?, ?, ?, ?)",
                (job_id, stream_id, row[0], json.dumps(event)),
            )

    def events(self, job_id: str, stream_id: str, *, pending_only: bool = False) -> list[dict[str, Any]]:
        condition = "AND delivered = 0" if pending_only else ""
        rows = self.db.execute(
            f"SELECT offset, event FROM events WHERE job_id = ? AND stream_id = ? {condition} ORDER BY offset",
            (job_id, stream_id),
        ).fetchall()
        return [{"offset": row[0], **json.loads(row[1])} for row in rows]

    def event_batch(
        self, job_id: str, stream_id: str, max_events: int, max_bytes: int
    ) -> tuple[int, list[dict[str, Any]]]:
        """Read one bounded prefix, measuring the JSON body exactly as AdminClient serializes it."""
        rows = self.db.execute(
            "SELECT offset, event FROM events WHERE job_id = ? AND stream_id = ? AND delivered = 0 "
            "ORDER BY offset LIMIT ?",
            (job_id, stream_id, max_events),
        )
        events = []
        first = size = 0
        for offset, raw in rows:
            if not events:
                first = offset
                size = len(json.dumps({"stream_id": stream_id, "offset": first, "events": []}).encode())
            # emit() stores json.dumps(event), also the wire encoding. The list separator is ", ".
            size += len(raw.encode()) + (2 if events else 0)
            if size > max_bytes:
                if not events:
                    raise ValueError(f"event at offset {offset} exceeds the admin request size limit")
                break
            events.append(json.loads(raw))
        return first, events

    def stream_ids(self, job_id: str) -> list[str]:
        rows = self.db.execute(
            "SELECT DISTINCT stream_id FROM events WHERE job_id = ? ORDER BY stream_id", (job_id,)
        ).fetchall()
        return [row[0] for row in rows]

    def mark_events(self, job_id: str, stream_id: str, through: int) -> None:
        with self.db:
            self.db.execute(
                "UPDATE events SET delivered = 1 WHERE job_id = ? AND stream_id = ? AND offset <= ?",
                (job_id, stream_id, through),
            )

    def artifact(self, job_id: str, name: str, content: bytes) -> None:
        if not name or name in (".", "..") or "/" in name or "\\" in name or name.startswith("."):
            raise ValueError("artifact name must be a flat, visible file name")
        with self.db:
            self.db.execute(
                "INSERT INTO artifacts(job_id, name, content) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (job_id, name, content),
            )
            existing = self.db.execute(
                "SELECT content FROM artifacts WHERE job_id = ? AND name = ?", (job_id, name)
            ).fetchone()
            if existing[0] != content:
                raise ValueError(f"artifact {name!r} is immutable")

    def artifact_content(self, job_id: str, name: str) -> bytes | None:
        row = self.db.execute(
            "SELECT content FROM artifacts WHERE job_id = ? AND name = ? AND delivered = 0", (job_id, name)
        ).fetchone()
        return None if row is None else bytes(row[0])

    def artifacts(self, job_id: str, *, pending_only: bool = False) -> list[tuple[str, bytes]]:
        condition = "AND delivered = 0" if pending_only else ""
        rows = self.db.execute(
            f"SELECT name, content FROM artifacts WHERE job_id = ? {condition} ORDER BY name", (job_id,)
        ).fetchall()
        return [(row[0], bytes(row[1])) for row in rows]

    def artifact_names(self, job_id: str, *, pending_only: bool = False) -> list[str]:
        condition = "AND delivered = 0" if pending_only else ""
        return [
            row[0]
            for row in self.db.execute(
                f"SELECT name FROM artifacts WHERE job_id = ? {condition} ORDER BY name", (job_id,)
            )
        ]

    def mark_artifact(self, job_id: str, name: str) -> None:
        with self.db:
            self.db.execute("UPDATE artifacts SET delivered = 1 WHERE job_id = ? AND name = ?", (job_id, name))

    def finish(self, job_id: str, result: ExecutionResult) -> None:
        with self.db:
            self.db.execute(
                "UPDATE jobs SET finish = COALESCE(finish, ?) WHERE job_id = ?",
                (json.dumps(result.finish_payload()), job_id),
            )

    def finish_payload(self, job_id: str, *, pending_only: bool = False) -> dict[str, Any] | None:
        condition = "AND json_extract(finish, '$.delivered') IS NULL" if pending_only else ""
        row = self.db.execute(f"SELECT finish FROM jobs WHERE job_id = ? {condition}", (job_id,)).fetchone()
        return None if row is None or row[0] is None else json.loads(row[0])

    def mark_finished(self, job_id: str) -> None:
        payload = self.finish_payload(job_id)
        if payload is None:
            return
        payload["delivered"] = True
        with self.db:
            self.db.execute("UPDATE jobs SET finish = ? WHERE job_id = ?", (json.dumps(payload), job_id))

    def pending_jobs(self) -> list[str]:
        rows = self.db.execute(
            "SELECT job_id FROM jobs WHERE finish IS NULL OR json_extract(finish, '$.delivered') IS NULL ORDER BY rowid"
        ).fetchall()
        return [row[0] for row in rows]


class ExecutionContext:
    def __init__(self, store: DurableStore, job: ClaimedJob, *, runner_token: str | None = None) -> None:
        self.store = store
        self.job = job
        self._runner_token = runner_token

    def child_env(self, names: tuple[str, ...], sensitive_names: set[str]) -> dict[str, str]:
        return child_environment(names, sensitive_names, self._runner_token)

    def emit(self, stream_id: str, event: dict[str, Any]) -> None:
        self.store.emit(self.job.job_id, stream_id, event)

    def artifact(self, name: str, content: bytes) -> None:
        self.store.artifact(self.job.job_id, name, content)

    def json_artifact(self, name: str, value: object) -> None:
        self.artifact(name, json_bytes(value))
