from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from typing import Any, Protocol

from simulhausen.remote_runner.client import AdminClient, AdminUnavailable
from simulhausen.remote_runner.models import ClaimedJob, ExecutionResult, RunnerConfig
from simulhausen.remote_runner.store import DurableStore, ExecutionContext, SpoolBusy

log = logging.getLogger(__name__)


class Executor(Protocol):
    async def execute(self, job: ClaimedJob, context: ExecutionContext) -> ExecutionResult: ...


class PullRunner:
    def __init__(self, config: RunnerConfig, *, executor: Executor | None = None) -> None:
        self.config = config
        self.store = DurableStore(config.state_dir)
        self.executor = executor

    def close(self) -> None:
        self.store.close()

    async def deliver_job(self, claim: dict[str, Any]) -> ExecutionResult:
        try:
            with self.store.worker_lock():
                self._recover_interrupted()
                return await self._execute(claim)
        except SpoolBusy:
            return ExecutionResult("unverified", "another runner process owns the active attempt")

    async def _execute(self, claim: dict[str, Any]) -> ExecutionResult:
        job = self.store.add_job(claim)
        if (existing := self.store.finish_payload(job.job_id)) is not None:
            return ExecutionResult(existing["status"], existing.get("reason"), existing.get("metadata", {}))
        context = ExecutionContext(self.store, job, runner_token=self.config.token)
        context.artifact(f"scenario.{job.payload['format']}", job.scenario_bytes)
        try:
            if self.executor is None:
                result = ExecutionResult("unverified", "no executor configured")
            else:
                result = await self.executor.execute(job, context)
        except asyncio.CancelledError:
            self.store.finish(job.job_id, ExecutionResult("unverified", "runner cancelled the active attempt"))
            raise
        except Exception as exc:  # noqa: BLE001 - executor failures are durable unverified outcomes
            reason = f"{type(exc).__name__}: {exc}".replace(self.config.token, "[redacted]")[:8000]
            result = ExecutionResult("unverified", reason)
        if "manifest.json" not in self.store.artifact_names(job.job_id):
            context.json_artifact("manifest.json", job.manifest())
        self.store.finish(job.job_id, result)
        return result

    def pending_deliveries(self) -> list[str]:
        return self.store.pending_jobs()

    def pending_events(self, job_id: str, stream_id: str) -> list[dict[str, Any]]:
        return self.store.events(job_id, stream_id, pending_only=True)

    def pending_artifact(self, job_id: str, name: str) -> bytes | None:
        return self.store.artifact_content(job_id, name)

    def pending_finish(self, job_id: str) -> dict[str, Any] | None:
        return self.store.finish_payload(job_id, pending_only=True)

    async def run_once(self) -> ExecutionResult | None:
        with self.store.worker_lock():
            self._recover_interrupted()
            try:
                return await self._cycle(AdminClient(self.config))
            except AdminUnavailable as exc:
                log.warning("%s; delivery remains pending", exc)
                return None

    async def _cycle(self, client: AdminClient) -> ExecutionResult | None:
        for job_id in self.pending_deliveries():
            # A failed flush leaves the claim ID untouched. Never claim past undelivered work.
            await self._flush(client, job_id)
        request_id = self.store.claim_request_id()
        if request_id is None:
            request_id = str(uuid.uuid4())
            self.store.set_claim_request_id(request_id)
        claim = await client.claim(request_id)
        if claim is None:
            self.store.set_claim_request_id(str(uuid.uuid4()))
            return None

        job_id = str(claim["job_id"])
        execution = asyncio.create_task(self._execute(claim))
        delay = self.config.poll_interval
        try:
            while not execution.done():
                try:
                    await self._flush(client, job_id)
                    delay = self.config.poll_interval
                except AdminUnavailable:
                    delay = self._backoff(delay)
                await asyncio.wait({execution}, timeout=delay)
            result = execution.result()
        finally:
            if not execution.done():
                execution.cancel()
                await asyncio.gather(execution, return_exceptions=True)

        self.store.set_claim_request_id(str(uuid.uuid4()))
        try:
            await self._flush(client, job_id)
        except AdminUnavailable as exc:
            # run_once returns the local outcome even when finish delivery needs a later retry.
            log.warning("%s; delivery remains pending", exc)
        return result

    def _backoff(self, delay: float) -> float:
        return min(delay * 2, max(30, self.config.poll_interval))

    async def _poll(self, client: AdminClient) -> None:
        delay = self.config.poll_interval
        while True:
            try:
                await self._cycle(client)
            except AdminUnavailable as exc:
                log.warning("%s; retrying", exc)
                await asyncio.sleep(delay)
                delay = self._backoff(delay)
            else:
                delay = self.config.poll_interval
                await asyncio.sleep(delay)

    async def _heartbeat(self, client: AdminClient) -> None:
        while True:
            with contextlib.suppress(AdminUnavailable):
                await client.heartbeat()
            await asyncio.sleep(self.config.heartbeat_interval)

    async def run_forever(self) -> None:
        with self.store.worker_lock():
            self._recover_interrupted()
            client = AdminClient(self.config)
            tasks = [asyncio.create_task(op(client)) for op in (self._heartbeat, self._poll)]
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    def _recover_interrupted(self) -> None:
        for job_id in self.store.interrupted_jobs():
            self.store.finish(
                job_id,
                ExecutionResult("unverified", "runner restarted before the attempt finished; target was not replayed"),
            )

    async def flush(self, client: AdminClient, job_id: str) -> None:
        with self.store.worker_lock():
            await self._flush(client, job_id)

    async def _flush(self, client: AdminClient, job_id: str) -> None:
        # Only send a finish that was already durable when this pass started: execution
        # can append new streams and artifacts while a live network request is in flight.
        finish = self.store.finish_payload(job_id, pending_only=True)
        for stream_id in self.store.stream_ids(job_id):
            while True:
                offset, events = self.store.event_batch(
                    job_id, stream_id, self.config.event_batch_size, self.config.event_batch_bytes
                )
                if not events:
                    break
                await client.events(job_id, stream_id, offset, events)
                self.store.mark_events(job_id, stream_id, offset + len(events) - 1)
        for name in self.store.artifact_names(job_id, pending_only=True):
            content = self.store.artifact_content(job_id, name)
            assert content is not None
            await client.artifact(job_id, name, content)
            self.store.mark_artifact(job_id, name)
        if finish is not None:
            await client.finish(job_id, finish)
            self.store.mark_finished(job_id)
