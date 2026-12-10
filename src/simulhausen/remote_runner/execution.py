from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shlex
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from simulhausen.events import _attempt, _set_verdict, _span
from simulhausen.harbor.errors import ConfigError
from simulhausen.harbor.export import ExportOptions, export_tasks
from simulhausen.harbor.judge import _grade_transcript, needs_judge, prepare_judge, write_judge_outputs
from simulhausen.harbor.models import model_string
from simulhausen.harbor.paths import AGENT_LOGS_SUBDIR, RESULT_FILE, REWARD_FILE, TRAJECTORY_FILE, TRANSCRIPT_FILE
from simulhausen.harbor.play import _dialogue, build_simulator
from simulhausen.harbor.spec import load_scenarios, select_scenario
from simulhausen.harbor.targets import build_target
from simulhausen.harbor.transcript import read_transcript, write_play_outputs
from simulhausen.remote_runner.models import ClaimedJob, ExecutionResult, FinishStatus, json_bytes

if TYPE_CHECKING:
    from simulhausen.remote_runner.registry import EnvironmentRegistry
    from simulhausen.remote_runner.store import ExecutionContext


class EventCollector:
    def __init__(self, context: ExecutionContext, root: Path, prefix: str = "sdk") -> None:
        self.context = context
        self.root = root
        self.prefix = prefix
        self.positions: dict[Path, int] = {}

    def poll(self) -> None:
        if not self.root.exists():
            return
        for path in self.root.rglob("*.jsonl"):
            if not path.is_file():
                continue
            start = self.positions.get(path, 0)
            try:
                with path.open("rb") as stream:
                    stream.seek(start)
                    data = stream.read()
            except PermissionError:
                if self.prefix != "harbor":
                    raise
                # Rootful Docker may leave SDK streams owned by the container user until teardown.
                continue
            complete = data.rsplit(b"\n", 1)
            if len(complete) != 2:
                continue
            consumed, _remainder = complete
            self.positions[path] = start + len(consumed) + 1
            for line in consumed.splitlines():
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise TypeError(f"event stream {path} contains a non-object")
                stream_id = (
                    path.stem
                    if self.prefix == "sdk"
                    else f"{self.prefix}:{path.relative_to(self.root).as_posix().replace('/', ':')}"
                )
                if len(stream_id) > 200:
                    stream_id = f"{self.prefix}:{hashlib.sha256(str(path).encode()).hexdigest()}"
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", stream_id):
                    raise ValueError(f"event stream ID {stream_id!r} is not accepted by the admin protocol")
                self.context.emit(stream_id, event)

    async def follow(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            self.poll()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=0.05)
        self.poll()


class InputClient(Protocol):
    async def input_artifact(self, job_id: str, name: str) -> bytes: ...


class ScenarioExecutor:
    def __init__(
        self,
        registry: EnvironmentRegistry,
        client: InputClient | None = None,
        *,
        sensitive_env: tuple[str, ...] = (),
    ) -> None:
        self.registry = registry
        self.client = client
        self.sensitive_env = {"SIMULHAUSEN_RUNNER_TOKEN", *sensitive_env}

    async def execute(self, job: ClaimedJob, context: ExecutionContext) -> ExecutionResult:
        if job.payload.get("environment") != self.registry.name:
            raise ValueError(f"job environment does not match registered environment {self.registry.name!r}")
        work = self._work_directory(context, job)
        scenario_path = work / f"scenario.{job.payload['format']}"
        scenario_path.write_bytes(job.scenario_bytes)
        admin_manifest = job.payload.get("manifest", {})
        if suite_name := admin_manifest.get("suite"):
            if not isinstance(suite_name, str) or suite_name not in self.registry.suites:
                raise ValueError(f"pytest suite {suite_name!r} is not registered")
            context.json_artifact("manifest.json", {**job.manifest(), "suite": suite_name})
            return await self._pytest(suite_name, context, work)
        spec = select_scenario(load_scenarios(scenario_path), job.payload.get("scenario_id"), scenario_path)
        judge_alias, judge_model = self.registry.judge_model(job.payload.get("inputs", {}))
        if judge_model is not None:
            spec = spec.model_copy(update={"judge_model": judge_model})
        if job.operation == "regrade":
            source_transcript, source_manifest = await self._check_source(context, job, None, work)
            manifest = {
                **job.manifest(),
                "resolution": source_manifest.get("resolution"),
                "judge_alias": judge_alias,
            }
            context.json_artifact("manifest.json", manifest)
            return await self._regrade(spec, job, context, work, source_transcript)
        target, resolution = self.registry.target(spec.target)
        source_transcript = None
        if job.operation == "repeat":
            source_transcript, _ = await self._check_source(context, job, resolution, work)
        manifest = {**job.manifest(), "resolution": resolution, "judge_alias": judge_alias}
        context.json_artifact("manifest.json", manifest)
        if self.registry.backend == "harbor":
            return await self._harbor(spec, target, job, context, work, source_transcript)
        return await self._play(spec, target, context, work, source_transcript=source_transcript)

    def _work_directory(self, context: ExecutionContext, job: ClaimedJob) -> Path:
        job_id = str(uuid.UUID(job.job_id))
        path = context.store.directory / "jobs" / job_id
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        return path

    async def _check_source(
        self, context: ExecutionContext, job: ClaimedJob, resolution: dict[str, Any] | None, work: Path
    ) -> tuple[Any, dict[str, Any]]:
        if self.client is None or not job.payload.get("source_job_id"):
            raise ValueError(f"{job.operation} requires source_job_id and authorized source inputs")
        raw_manifest = await self.client.input_artifact(job.job_id, "manifest.json")
        source = json.loads(raw_manifest)
        if source.get("job_id") != job.payload["source_job_id"]:
            raise ValueError("source manifest belongs to a different job")
        context.artifact("source-manifest.json", raw_manifest)
        if resolution is not None:
            if source.get("resolution") != resolution:
                raise ValueError("the source registration changed; refusing to repeat under different settings")
            if source.get("scenario_sha256") != job.payload.get("scenario_sha256"):
                raise ValueError("repeat requires the source attempt's exact scenario revision")
            if "repeat" not in resolution:
                raise ValueError("target has no versioned repeat contract and retained initial snapshot")
        raw = await self.client.input_artifact(job.job_id, "transcript.json")
        context.artifact("source-transcript.json", raw)
        path = work / "source-transcript.json"
        path.write_bytes(raw)
        return read_transcript(path), source

    async def _play(
        self, spec: Any, target: dict[str, Any], context: ExecutionContext, work: Path, *, source_transcript: Any = None
    ) -> ExecutionResult:
        spec.require_gradable()
        judge_model = self._effective_judge_model(spec)
        judge = prepare_judge(spec, judge_model)
        adapter = build_target(target)
        simulator = build_simulator(spec, None) if spec.uses_simulator() else None
        _, resolution = self.registry.target(spec.target)
        repeat = resolution.get("repeat")

        async def before_input(adapter: Any, world: Any) -> None:
            if context.job.operation == "repeat" and repeat is not None:
                expected = self._snapshot_hash(source_transcript, repeat["initial_snapshot"])
                observed = self._value_hash(await world.read_snapshot(repeat["initial_reader"], adapter))
                if observed != expected:
                    raise ValueError("actual initial world does not match the source attempt; no target input was sent")

        out = work / "out"
        events = work / "events"
        out.mkdir(exist_ok=True)
        collector = EventCollector(context, events)
        stop = asyncio.Event()
        follower = asyncio.create_task(collector.follow(stop))

        def progress(transcript: Any) -> None:
            write_play_outputs(out, transcript)

        try:
            with _attempt("run", events):
                with _span("phase", "play"):
                    transcript = await _dialogue(
                        spec,
                        target,
                        adapter,
                        simulator,
                        progress,
                        keep_dialogue_on_cancel=True,
                        replay=source_transcript if context.job.operation == "repeat" else None,
                        before_input=before_input,
                    )
                progress(transcript)
                with _span("phase", "grade"):
                    judgement = await _grade_transcript(spec, transcript, judge=judge)
                _set_verdict(judgement.status)
        finally:
            stop.set()
            await follower
        judgement.result.attempt_id = context.job.job_id
        write_judge_outputs(out, judgement)
        self._save_result(context, out, judgement.transcript)
        status = cast("FinishStatus", {"pass": "pass", "fail": "fail", "warn": "unverified"}[judgement.status.value])
        metadata = self._comparison_metadata(spec, context.job, effective_model=judge_model)
        metadata.update(world_seed=transcript.world_seed, generated_inputs=transcript.generated_inputs)
        if repeat:
            initial_hash = self._snapshot_hash(transcript, repeat["initial_snapshot"])
            metadata.update(
                repeatable=True,
                repeat_verified=context.job.operation == "repeat",
                repeat_contract=repeat["contract"],
                initial_world={"snapshot": repeat["initial_snapshot"], "sha256": initial_hash},
            )
        else:
            metadata.update(repeatable=False, repeat_verified=False)
        return ExecutionResult(status, None if status == "pass" else judgement.result.failure_summary(), metadata)

    async def _regrade(
        self, spec: Any, job: ClaimedJob, context: ExecutionContext, work: Path, transcript: Any
    ) -> ExecutionResult:
        from simulhausen.harbor.judge import judge_transcript

        judge_model = self._effective_judge_model(spec)
        out = work / "out"
        events = work / "events"
        out.mkdir(exist_ok=True)
        write_play_outputs(out, transcript)
        collector = EventCollector(context, events)
        stop = asyncio.Event()
        follower = asyncio.create_task(collector.follow(stop))
        try:
            judgement = await judge_transcript(spec, transcript, model=judge_model, events_dir=events)
        finally:
            stop.set()
            await follower
        judgement.result.attempt_id = job.job_id
        write_judge_outputs(out, judgement)
        self._save_result(context, out, transcript)
        status = cast("FinishStatus", {"pass": "pass", "fail": "fail", "warn": "unverified"}[judgement.status.value])
        metadata = self._comparison_metadata(spec, context.job, effective_model=judge_model)
        metadata.update(
            world_seed=transcript.world_seed,
            generated_inputs=transcript.generated_inputs,
            repeatable=False,
            repeat_verified=False,
        )
        return ExecutionResult(status, None if status == "pass" else judgement.result.failure_summary(), metadata)

    @staticmethod
    def _value_hash(value: Any) -> str:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return hashlib.sha256(raw).hexdigest()

    @classmethod
    def _snapshot_hash(cls, transcript: Any, name: str) -> str:
        snapshot = next((item.value for item in transcript.snapshots if item.name == name), None)
        if snapshot is None and not any(item.name == name for item in transcript.snapshots):
            raise ValueError(f"required initial snapshot {name!r} was not retained")
        return cls._value_hash(snapshot)

    @staticmethod
    def _effective_judge_model(spec: Any) -> str | None:
        if needs_judge(spec):
            with contextlib.suppress(ConfigError):
                return model_string("judge", None, spec.judge_model)
        return None

    @staticmethod
    def _comparison_metadata(spec: Any, job: ClaimedJob, *, effective_model: str | None = None) -> dict[str, Any]:
        checks = [check.model_dump(mode="json") for check in spec.checks]
        grading_steps = []
        for index, step in enumerate(spec.steps):
            settings = step.model_dump(
                mode="json", include={"judge", "check", "wait_job", "wait_condition"}, exclude_none=True
            )
            if settings:
                grading_steps.append((index, settings))
        judge = {
            "model": spec.judge_model
            or os.environ.get("SIMULHAUSEN_JUDGE_MODEL")
            or os.environ.get("SIMULHAUSEN_MODEL"),
            "score_threshold": spec.score_threshold,
        }
        if not needs_judge(spec):
            judge["effective_model"] = None
        elif effective_model is not None:
            judge["effective_model"] = effective_model
        return {
            "provenance_version": 1,
            "scenario": {
                "id": spec.id,
                "revision": job.payload.get("revision"),
                "sha256": job.payload.get("scenario_sha256"),
            },
            "application_version": job.payload.get("application_version"),
            "criteria": spec.criteria,
            "checks": checks,
            "judge": judge,
            "grading_settings_sha256": ScenarioExecutor._value_hash(
                {
                    "criteria": spec.criteria,
                    "checks": checks,
                    "score_threshold": spec.score_threshold,
                    "additional_context": spec.additional_context,
                    "script": grading_steps,
                }
            ),
        }

    async def _harbor(
        self,
        spec: Any,
        target: dict[str, Any],
        job: ClaimedJob,
        context: ExecutionContext,
        work: Path,
        source_transcript: Any = None,
    ) -> ExecutionResult:
        settings = self.registry.harbor
        command = settings.get("command")
        if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
            raise ValueError("Harbor environment needs a developer-owned command array")
        compose = settings.get("compose")
        compose_path = None
        if compose is not None:
            compose_path = Path(compose)
            if not compose_path.is_absolute():
                compose_path = self.registry.root / compose_path
        export = ExportOptions(
            output_dir=work / "tasks",
            mode=settings.get("mode", "verifier"),
            simulhausen_spec=settings.get("simulhausen_spec"),
            pip=settings.get("pip", []),
            env=settings.get("env", []),
            compose=compose_path,
        )
        _, resolution = self.registry.target(spec.target)
        repeat = resolution.get("repeat")
        if job.operation == "repeat" and export.mode != "verifier":
            raise ValueError("Harbor repeat requires verifier mode so the initial world is checked before target input")
        resolved_scenario = work / "resolved-scenario.json"
        resolved_scenario.write_bytes(json_bytes(spec.model_copy(update={"target": target}).to_json_dict()))
        (task,) = export_tasks([resolved_scenario], export)
        expected = None
        if job.operation == "repeat":
            if repeat is None:
                raise ValueError("Harbor repeat requires a versioned contract and retained initial snapshot")
            expected = self._snapshot_hash(source_transcript, repeat["initial_snapshot"])
            test_dir = task / "tests"
            source_path = test_dir / "source-transcript.json"
            source_path.write_bytes(json_bytes(source_transcript.model_dump(mode="json")))
            verify_command = [
                "python",
                "-m",
                "simulhausen.remote_runner.harbor_verify",
                "--scenario",
                "/tests/scenario.json",
                "--replay",
                "/tests/source-transcript.json",
                "--out",
                "/logs/verifier",
                "--attempt-id",
                job.job_id,
                "--contract",
                repeat["contract"],
                "--snapshot",
                repeat["initial_snapshot"],
                "--reader",
                repeat["initial_reader"],
            ]
            script = test_dir / "test.sh"
            script.write_text("#!/bin/bash\nmkdir -p /logs/verifier\n" + shlex.join(verify_command) + "\n")
            script.chmod(0o755)
        run_dir = work / "harbor-run"
        run_dir.mkdir()
        resolved = [part.format(tasks=work / "tasks", job_id=job.job_id) for part in command]
        jobs_dir = run_dir / "jobs"
        process = await asyncio.create_subprocess_exec(
            *resolved,
            cwd=run_dir,
            env=context.child_env(
                tuple(settings.get("env_passthrough", [])) + tuple(settings.get("env", [])), self.sensitive_env
            ),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        collector = EventCollector(context, jobs_dir, prefix="harbor")
        stop = asyncio.Event()
        follower = asyncio.create_task(collector.follow(stop))
        try:
            output, _ = await process.communicate()
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            output, _ = await process.communicate()
            context.artifact("harbor-output.txt", output)
            raise
        finally:
            stop.set()
            await follower
            self._save_events(context)
        context.artifact("harbor-output.txt", output)
        trials = [path for path in (jobs_dir / job.job_id).glob("*/verifier") if path.is_dir()]
        # A Harbor verifier may resolve its judge inside the task environment.
        metadata = self._comparison_metadata(spec, job)
        metadata.update(repeatable=False, repeat_verified=False)
        if len(trials) != 1:
            return ExecutionResult(
                "unverified", f"Harbor exited {process.returncode} with {len(trials)} trial log directories", metadata
            )
        (verifier,) = trials
        agent = verifier.parent / "agent"
        dialogue = verifier if export.mode == "verifier" else agent / AGENT_LOGS_SUBDIR
        if export.mode == "agent" and not (dialogue / TRANSCRIPT_FILE).is_file():
            dialogue = agent
        proof_path = verifier / "repeat-verification.json"
        for source, name in (
            (dialogue / TRANSCRIPT_FILE, TRANSCRIPT_FILE),
            (dialogue / TRAJECTORY_FILE, TRAJECTORY_FILE),
            (verifier / "transcript.md", "transcript.md"),
            (verifier / REWARD_FILE, REWARD_FILE),
            (proof_path, proof_path.name),
            (verifier / "test-stdout.txt", "harbor-verifier-stdout.txt"),
            (verifier / "test-stderr.txt", "harbor-verifier-stderr.txt"),
            (verifier.parent / "result.json", "harbor-trial.json"),
        ):
            if source.is_file():
                context.artifact(name, source.read_bytes())
        transcript_path = dialogue / TRANSCRIPT_FILE
        snapshots = []
        if transcript_path.is_file():
            saved = json.loads(transcript_path.read_text())
            metadata.update(world_seed=saved.get("world_seed"), generated_inputs=saved.get("generated_inputs", {}))
            snapshots = saved.get("snapshots", [])
        result_path = verifier / RESULT_FILE
        payload = {}
        if result_path.is_file():
            raw_result = result_path.read_bytes()
            context.artifact("harbor-result.json", raw_result)
            payload = json.loads(raw_result)
            payload["attempt_id"] = job.job_id
            if isinstance(record := payload.get("record"), dict):
                record["attempt_id"] = job.job_id
                # This verifier graded the transcript recorded by this newly executed trial.
                record.pop("target_calls_replayed", None)
            context.json_artifact("result.json", payload)
            snapshots = payload.get("snapshots", snapshots)
        context.json_artifact("snapshots.json", snapshots)
        if repeat:
            initial = next(
                (item for item in snapshots if item.get("name") == repeat["initial_snapshot"]),
                None,
            )
            metadata.update(
                repeatable=export.mode == "verifier" and initial is not None and bool(payload),
                repeat_contract=repeat["contract"],
            )
            if initial is not None:
                metadata["initial_world"] = {"snapshot": initial["name"], "sha256": self._value_hash(initial["value"])}
            if job.operation == "repeat":
                proof = json.loads(proof_path.read_bytes()) if proof_path.is_file() else {}
                verified = (
                    proof.get("verified_before_input") is True
                    and proof.get("contract") == repeat["contract"]
                    and proof.get("snapshot") == repeat["initial_snapshot"]
                    and proof.get("reader") == repeat["initial_reader"]
                    and proof.get("initial_world_sha256") == expected
                )
                if not verified:
                    metadata["repeatable"] = False
                    reason = proof.get("reason") or "Harbor did not verify the initial world before target input"
                    return ExecutionResult("unverified", reason, metadata)
                metadata["repeat_verified"] = True
        status = payload.get("status")
        if status == "pass":
            return ExecutionResult("pass", metadata=metadata)
        if status == "fail":
            return ExecutionResult("fail", payload.get("reason") or "Harbor scenario failed", metadata)
        return ExecutionResult(
            "unverified", payload.get("reason") or f"Harbor exited {process.returncode} without a verdict", metadata
        )

    async def _pytest(self, name: str, context: ExecutionContext, work: Path) -> ExecutionResult:
        suite = self.registry.suites[name]
        report = work / "pytest-report.json"
        events = work / "events"
        command = [
            *suite.command,
            "--sim-events",
            str(events),
            "--sim-report",
            str(report),
            "--sim-report-md",
            str(work / "pytest-report.md"),
        ]
        collector = EventCollector(context, events)
        stop = asyncio.Event()
        follower = asyncio.create_task(collector.follow(stop))
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=suite.cwd,
            env=context.child_env(suite.env_passthrough, self.sensitive_env),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            output, _ = await process.communicate()
        except asyncio.CancelledError:
            process.terminate()
            await process.communicate()
            raise
        finally:
            stop.set()
            await follower
        context.artifact("pytest-output.txt", output)
        for artifact in (report, work / "pytest-report.md"):
            if artifact.is_file():
                context.artifact(artifact.name, artifact.read_bytes())
        self._save_events(context)
        if process.returncode == 0:
            return ExecutionResult("pass")
        if process.returncode == 1:
            return ExecutionResult("fail", "registered pytest suite reported a failed test; see pytest-output.txt")
        return ExecutionResult(
            "unverified", f"registered pytest suite exited {process.returncode}; see pytest-output.txt"
        )

    def _save_events(self, context: ExecutionContext) -> None:
        envelopes = [
            {
                "stream_id": stream_id,
                "offset": event["offset"],
                "event": {k: v for k, v in event.items() if k != "offset"},
            }
            for stream_id in context.store.stream_ids(context.job.job_id)
            for event in context.store.events(context.job.job_id, stream_id)
        ]
        context.artifact(
            "events.jsonl",
            b"".join((json.dumps(item, separators=(",", ":")) + "\n").encode() for item in envelopes),
        )

    def _save_result(self, context: ExecutionContext, out: Path, transcript: Any) -> None:
        result = json.loads((out / "simulhausen-result.json").read_bytes())
        result["attempt_id"] = context.job.job_id
        context.json_artifact("result.json", result)
        context.artifact("transcript.json", (out / "transcript.json").read_bytes())
        context.artifact("transcript.md", (out / "transcript.md").read_bytes())
        context.artifact("trajectory.json", (out / "trajectory.json").read_bytes())
        context.json_artifact("snapshots.json", [snapshot.model_dump(mode="json") for snapshot in transcript.snapshots])
        self._save_events(context)
