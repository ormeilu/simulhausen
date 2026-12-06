from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from pathlib import Path

Operation = Literal["execute", "repeat", "regrade"]
FinishStatus = Literal["pass", "fail", "unverified"]


@dataclass(frozen=True)
class RunnerConfig:
    url: str
    token: str = field(repr=False)
    state_dir: Path
    environment: str
    poll_interval: float = 1.0
    heartbeat_interval: float = 10.0
    event_batch_size: int = 100
    event_batch_bytes: int = 4 * 1024 * 1024
    request_timeout: float = 30.0

    def __post_init__(self) -> None:
        if not isinstance(self.token, str) or not self.token.strip() or "\r" in self.token or "\n" in self.token:
            raise ValueError("runner bearer must be a non-empty single-line token")
        url = urlsplit(self.url)
        if (
            url.scheme not in {"https", "http"}
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
        ):
            raise ValueError("runner.url must be an HTTP(S) base URL without credentials, query or fragment")
        if url.port == 0:
            raise ValueError("invalid runner.url port")
        for value in (self.poll_interval, self.heartbeat_interval, self.request_timeout):
            if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
                raise ValueError("runner intervals and request_timeout must be finite positive numbers")
        for value, maximum in ((self.event_batch_size, 500), (self.event_batch_bytes, 4 * 1024 * 1024)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError("event batches require 1..500 events and at most 4 MiB")


@dataclass(frozen=True)
class ClaimedJob:
    payload: dict[str, Any]

    def __getattr__(self, name: str) -> Any:
        try:
            return self.payload[name]
        except KeyError:
            raise AttributeError(name) from None

    @property
    def job_id(self) -> str:
        return str(self.payload["job_id"])

    @property
    def operation(self) -> Operation:
        value = self.payload.get("operation", "execute")
        if value not in ("execute", "repeat", "regrade"):
            raise ValueError(f"unsupported operation {value!r}")
        return value

    @property
    def scenario_bytes(self) -> bytes:
        if self.payload.get("format") not in ("toml", "json"):
            raise ValueError("scenario format must be toml or json")
        if self.payload.get("attempt_id") != self.job_id:
            raise ValueError("attempt_id must equal job_id")
        raw = str(self.payload["scenario_text"]).encode()
        expected = self.payload.get("scenario_sha256")
        if expected != hashlib.sha256(raw).hexdigest():
            raise ValueError("scenario_sha256 does not match the claimed scenario bytes")
        return raw

    def manifest(self) -> dict[str, Any]:
        return {
            "format": "simulhausen-runner-manifest/1",
            "job_id": self.job_id,
            "attempt_id": self.payload.get("attempt_id", self.job_id),
            "run_id": self.payload.get("run_id"),
            "project_id": self.payload.get("project_id"),
            "scenario_id": self.payload.get("scenario_id"),
            "revision": self.payload.get("revision"),
            "scenario_sha256": self.payload.get("scenario_sha256"),
            "application_version": self.payload.get("application_version"),
            "environment": self.payload.get("environment"),
            "operation": self.operation,
            "source_job_id": self.payload.get("source_job_id"),
            "inputs": self.payload.get("inputs", {}),
            "admin_manifest": self.payload.get("manifest", {}),
        }


@dataclass(frozen=True)
class ExecutionResult:
    status: FinishStatus
    reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def finish_payload(self) -> dict[str, Any]:
        return {"status": self.status, "reason": self.reason, "metadata": self.metadata}


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
