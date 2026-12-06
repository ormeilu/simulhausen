"""Agent phase: play a scenario's dialogue with the agent under test, without grading it.

The dialogue loop is :func:`simulhausen.run` itself, with the agent under test and the
user simulator but no judge: the criteria stay with the verifier, which grades the
recorded dialogue later. The scenario's script is translated into simulhausen script
steps, and a few callables between them watch the run: one keeps the live
:class:`~simulhausen.ScenarioState` (the runner mutates that one object throughout, so
it survives an exception), checkpoint steps note how many messages the dialogue had when
they were reached, injected replies note their index, and the proceed steps note why
they stopped, which becomes the transcript's ``stop_reason``.

Without a judge nothing ends a ``proceed`` early except the simulator reporting the goal
reached, so a dialogue ends there, at ``max_turns``, at a ``judge = true`` step or at the
end of the script.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import TYPE_CHECKING, Any, Literal

from simulhausen import __version__
from simulhausen.agents import UserSimulatorAgent, _fence
from simulhausen.config import get_config
from simulhausen.events import _attempt, _set_verdict, _span
from simulhausen.exceptions import SimulationHarnessError
from simulhausen.harbor.judge import _grade_transcript, prepare_judge
from simulhausen.harbor.models import resolve_model
from simulhausen.harbor.spec import SimulatedUserSpec, TargetParticipantSpec
from simulhausen.harbor.targets import build_target, import_object, redact_target
from simulhausen.harbor.transcript import (
    Checkpoint,
    ConditionWait,
    JobStart,
    JobWait,
    ScenarioRef,
    WorldSnapshot,
    build_transcript,
)
from simulhausen.runner import _play, _StepGroup
from simulhausen.script import agent, message, proceed, reply, send, user
from simulhausen.world import AttemptWorld, JobWaitError, WorldRegistry

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping
    from pathlib import Path

    from pydantic import JsonValue

    from simulhausen.harbor.judge import Judgement
    from simulhausen.harbor.spec import ScenarioSpec, ScriptStepSpec, WaitConditionSpec
    from simulhausen.harbor.transcript import StopReason, Transcript
    from simulhausen.script import ScriptStep
    from simulhausen.types import AgentAdapter, ScenarioState

__all__ = ["build_simulator", "play", "play_and_judge"]


def build_simulator(spec: ScenarioSpec, model: str | None) -> UserSimulatorAgent:
    """The user simulator for ``spec``, on the model ``--model`` or the environment names.

    Module-level so tests (and embedders) can swap in a simulator that needs no model.
    """
    return UserSimulatorAgent(
        resolve_model("simulator", model, spec.simulator_model),
        persona=spec.persona,
        system_prompt=spec.simulator_prompt,
    )


def build_participant_simulator(
    declaration: SimulatedUserSpec, scenario: ScenarioSpec, model: str | None
) -> UserSimulatorAgent:
    """Create one simulator with its own goal and known facts."""
    facts = json.dumps(declaration.facts, ensure_ascii=False, sort_keys=True)
    persona = f"Your goal:\n{_fence('goal', declaration.goal)}\n\nKnown facts:\n{_fence('facts', facts)}"
    return UserSimulatorAgent(resolve_model("simulator", model, scenario.simulator_model), persona=persona)


class _Recorder:
    """Builds the runner script for a scenario and records what happens while it runs."""

    def __init__(
        self,
        spec: ScenarioSpec,
        adapter: AgentAdapter,
        world: AttemptWorld,
        max_turns: int,
        on_progress: Callable[[ScenarioState], None] | None = None,
    ) -> None:
        self.adapter = adapter
        self.world = world
        self.snapshots: list[WorldSnapshot] = []
        self.job_starts: list[JobStart] = []
        self.job_waits: list[JobWait] = []
        self.condition_waits: list[ConditionWait] = []
        self.spec = spec
        self.max_turns = max_turns
        self.on_progress = on_progress
        self.state: ScenarioState | None = None
        self.checkpoints: list[Checkpoint] = []
        self.injected: list[int] = []
        self.stop_reason: StopReason = "script_end"

    def script(self) -> list[_StepGroup]:
        return [
            _StepGroup(step.kind, index, [*self._translate(index, step), self._progress])
            for index, step in enumerate(self.spec.steps)
        ]

    def _progress(self, state: ScenarioState) -> None:
        if self.on_progress is not None:
            self.on_progress(state)

    def start(self, state: ScenarioState) -> None:
        self.state = state
        state.world = self.world
        if self.world.generated_inputs:
            self._progress(state)

    def _message_added(self, state: ScenarioState) -> None:
        # A later message step means the dialogue did not end where a proceed stopped.
        self.stop_reason = "script_end"

    def _reply_injected(self, state: ScenarioState) -> None:
        # The script wrote this assistant message, not the agent under test.
        self.injected.append(len(state.messages) - 1)
        self._message_added(state)

    def _translate(self, index: int, step: ScriptStepSpec) -> list[ScriptStep]:
        if condition := step.wait_condition:
            return [self._wait_condition(index, condition)]
        if step.capture or step.mutate or step.advance or step.start_job or step.wait_job or step.collect_job:
            return [self._world_step(index, step)]
        if fixed := step.send:
            target_sender = fixed.sender == "agent" or isinstance(
                self.spec.participants.get(fixed.sender), TargetParticipantSpec
            )
            after = self._reply_injected if target_sender else self._message_added
            return [send(fixed.sender, fixed.recipient, fixed.content, channel=fixed.channel, kind=fixed.kind), after]
        if authored := step.reply:
            return [reply(authored.sender, authored.recipient, channel=authored.channel), self._message_added]
        if step.user is not None:
            return [user(None if step.user is True else step.user), self._message_added]
        if step.agent is True:
            return [agent(), self._message_added]
        if step.agent is not None:
            return [agent(step.agent), self._reply_injected]
        if step.message is not None:
            added = self._reply_injected if step.message.role == "assistant" else self._message_added
            return [message(step.message.role, step.message.content), added]
        if step.proceed is not None:
            return self._proceed(None if step.proceed is True else step.proceed.turns)
        if step.is_final_judge:
            # Always the last step (the loader enforces it), so the script ends right here.
            return [self._final_judge]
        return [self._checkpoint(index, "judge" if step.judge is not None else "check")]

    def _world_step(self, index: int, step: ScriptStepSpec) -> ScriptStep:
        async def record(state: ScenarioState) -> None:
            value: JsonValue = None
            if capture := step.capture:
                try:
                    value = await self.world.read_snapshot(capture.reader, self.adapter, step=index)
                except SimulationHarnessError as exc:
                    raise SimulationHarnessError(f"snapshot {capture.name!r} from {capture.reader!r}: {exc}") from exc
            elif mutation := step.mutate:
                await self.world.mutate(mutation.name, mutation.params)
            elif advance := step.advance:
                value = await self.world.advance(advance.seconds)
            elif start := step.start_job:
                await self.world.start_job(start.name, start.job, start.params)
                self.job_starts.append(JobStart(name=start.name, registration=start.job, step=index))
                state._opaque_tool_activity = True
            elif wait := step.wait_job:
                try:
                    await self.world.wait_job(wait.name, wait.timeout, wait.poll_interval)
                except JobWaitError as exc:
                    self.job_waits.append(JobWait(name=wait.name, step=index, status=exc.status, error=str(exc)))
                    raise
                except SimulationHarnessError as exc:
                    self.job_waits.append(JobWait(name=wait.name, step=index, status="unavailable", error=str(exc)))
                    raise
                self.job_waits.append(JobWait(name=wait.name, step=index, status="completed"))
            elif collect := step.collect_job:
                value = await self.world.collect_job(collect.name)
            if source := step.snapshot_source():
                name, reader = source
                try:
                    frozen = json.loads(json.dumps(value, allow_nan=False))
                    self.snapshots.append(WorldSnapshot(name=name, reader=reader, step=index, value=frozen))
                except (TypeError, ValueError) as exc:
                    raise SimulationHarnessError(f"snapshot {name!r} from {reader!r}: {exc}") from exc

        return record

    def _wait_condition(self, index: int, condition: WaitConditionSpec) -> ScriptStep:
        async def sample(deadline: float) -> JsonValue:
            async with asyncio.timeout_at(deadline) as timeout:
                value = await self.world.read_snapshot(condition.reader, self.adapter, step=index)
                frozen = json.loads(json.dumps(value, allow_nan=False))
            if timeout.expired():
                raise TimeoutError("reader did not complete before the condition deadline")
            return frozen

        async def record(state: ScenarioState) -> None:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + condition.timeout
            wait = ConditionWait(
                condition=condition, step=index, message_count=len(state.messages), status="unavailable"
            )
            try:
                # The per-reader operation timeout still applies inside the overall deadline.
                while loop.time() < deadline:
                    observed = await sample(deadline)
                    if loop.time() >= deadline:
                        break
                    wait.observed = observed
                    wait.samples += 1
                    if condition.matches(wait.observed):
                        wait.status = "matched"
                        return
                    await asyncio.sleep(min(condition.poll_interval, max(0, deadline - loop.time())))
            except (SimulationHarnessError, TimeoutError, ValueError, TypeError) as exc:
                detail = str(exc) or "reader did not complete before the condition deadline"
                wait.error = f"condition reader {condition.reader!r}: {detail}"
                raise SimulationHarnessError(wait.error) from exc
            else:
                if wait.samples == 0:
                    wait.error = f"condition reader {condition.reader!r} could not be sampled before the deadline"
                    raise SimulationHarnessError(wait.error)
                wait.status = "timed_out"
                wait.error = f"condition reader {condition.reader!r} did not match within {condition.timeout:g}s"
                raise RuntimeError(wait.error)
            finally:
                self.condition_waits.append(wait)

        return record

    def _proceed(self, turns: int | None) -> list[ScriptStep]:
        start = 0

        def before(state: ScenarioState) -> None:
            nonlocal start
            start = state.current_turn

        def after(state: ScenarioState) -> None:
            if turns is not None and state.current_turn - start >= turns:
                self.stop_reason = "script_end"
            elif state.current_turn >= self.max_turns:
                self.stop_reason = "max_turns"
            else:
                # No judge in play, so only the simulator's goal signal stops a proceed early.
                self.stop_reason = "goal_achieved"

        return [before, proceed(turns, on_step=self._progress), after]

    def _checkpoint(self, index: int, kind: Literal["judge", "check"]) -> ScriptStep:
        def record(state: ScenarioState) -> None:
            self.checkpoints.append(Checkpoint(kind=kind, step=index, message_count=len(state.messages)))

        return record

    def _final_judge(self, state: ScenarioState) -> None:
        self.stop_reason = "judge_step"


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _world_registry(target: Mapping[str, Any]) -> WorldRegistry:
    if "world_factory" not in target:
        return WorldRegistry()
    reference = target["world_factory"]
    if not isinstance(reference, str):
        raise SimulationHarnessError("world_factory must be a developer-owned Python import string")
    factory = import_object(reference, what="world_factory")
    if not callable(factory) or not isinstance(registry := factory(), WorldRegistry):
        raise SimulationHarnessError("world_factory must be a callable returning a fresh WorldRegistry")
    return registry


def _participants(
    spec: ScenarioSpec, world: AttemptWorld, model: str | None
) -> dict[str, AgentAdapter | UserSimulatorAgent]:
    participants: dict[str, AgentAdapter | UserSimulatorAgent] = {}
    speaking = {step.reply.sender for step in spec.steps if step.reply}
    for name, declaration in spec.participants.items():
        if isinstance(declaration, TargetParticipantSpec):
            try:
                participants[name] = world.registry.participants[declaration.registration]
            except KeyError:
                raise SimulationHarnessError(
                    f"target registration {declaration.registration!r} is unavailable"
                ) from None
        else:
            participants[name] = (
                build_participant_simulator(declaration, spec, model) if name in speaking else UserSimulatorAgent()
            )
    return participants


async def play(
    spec: ScenarioSpec,
    target: Mapping[str, Any],
    *,
    model: str | None = None,
    simulator: UserSimulatorAgent | None = None,
    on_progress: Callable[[Transcript], None] | None = None,
    keep_dialogue_on_cancel: bool = False,
    events_dir: str | Path | None = None,
) -> Transcript:
    """Play ``spec`` against the agent ``target`` describes and return the transcript.

    The simulator is built only when the script needs one (``user = true`` or a
    ``proceed`` step), on ``model`` or the model the environment or the scenario names;
    pass ``simulator`` to supply your own. Configuration problems (the target, the
    model) raise :class:`~simulhausen.harbor.ConfigError` before anything is played.
    Once the dialogue runs, a harness failure or an error of the agent under test does
    not raise: it ends up in the transcript (``harness_error``, ``error``), next to the
    messages played until then.

    A cancellation (a caller's ``asyncio.timeout``, ``task.cancel()``) propagates as usual.
    With ``keep_dialogue_on_cancel`` it ends the dialogue instead, recorded as a harness
    failure, and play returns what was played: the CLI sets it, since ``asyncio.run`` turns
    SIGINT (``timeout -s INT`` around ``play``) into a cancellation.
    """
    adapter = build_target(target)
    if simulator is None and spec.uses_simulator():
        simulator = build_simulator(spec, model)
    with _attempt("play", events_dir):
        return await _dialogue(spec, target, adapter, simulator, on_progress, keep_dialogue_on_cancel, model=model)


async def play_and_judge(
    spec: ScenarioSpec,
    target: Mapping[str, Any],
    *,
    model: str | None = None,
    events_dir: str | Path | None = None,
    on_progress: Callable[[Transcript], None] | None = None,
    on_played: Callable[[Transcript], None] | None = None,
    keep_dialogue_on_cancel: bool = False,
) -> Judgement:
    """Play and grade a file scenario in one attempt. Call ``on_played`` with the final transcript before grading."""
    spec.require_gradable()
    judge = prepare_judge(spec, model)
    adapter = build_target(target)
    simulator = build_simulator(spec, model) if spec.uses_simulator() else None
    with _attempt("run", events_dir):
        with _span("phase", "play"):
            transcript = await _dialogue(
                spec, target, adapter, simulator, on_progress, keep_dialogue_on_cancel, model=model
            )
        if on_played:
            on_played(transcript)
        with _span("phase", "grade"):
            judgement = await _grade_transcript(spec, transcript, judge=judge)
        _set_verdict(judgement.status)
        return judgement


async def _dialogue(
    spec: ScenarioSpec,
    target: Mapping[str, Any],
    adapter: AgentAdapter,
    simulator: UserSimulatorAgent | None,
    on_progress: Callable[[Transcript], None] | None,
    keep_dialogue_on_cancel: bool,
    *,
    replay: Transcript | None = None,
    before_input: Callable[[AgentAdapter, AttemptWorld], Awaitable[None]] | None = None,
    model: str | None = None,
) -> Transcript:
    started = time.perf_counter()
    scenario = ScenarioRef(id=spec.id, name=spec.name, description=spec.description)

    def progress(state: ScenarioState) -> None:
        # Written after every message and step: if play is killed (Harbor's agent timeout, SIGKILL), the judge
        # still finds the dialogue so far, marked as unfinished, instead of no transcript at all.
        if on_progress is not None:
            on_progress(
                build_transcript(
                    state,
                    scenario=scenario,
                    simulhausen_version=__version__,
                    checkpoints=recorder.checkpoints,
                    snapshots=recorder.snapshots,
                    job_starts=recorder.job_starts,
                    job_waits=recorder.job_waits,
                    condition_waits=recorder.condition_waits,
                    world_seed=world.seed,
                    generated_inputs=world.generated_inputs,
                    stop_reason="harness_error",
                    injected=recorder.injected,
                    harness_error=True,
                    error=f"play did not finish: stopped (killed or timed out) after {len(state.messages)} message(s)",
                    total_time=time.perf_counter() - started,
                    target=redact_target(target),
                )
            )

    world = AttemptWorld(WorldRegistry())
    participants: dict[str, AgentAdapter | UserSimulatorAgent] = {}
    setup_error: SimulationHarnessError | None = None
    try:
        world = AttemptWorld(_world_registry(target))
        declaration = spec.world
        generators = (
            {key: (value.name, value.params) for key, value in declaration.generate.items()} if declaration else {}
        )
        await world.initialize(
            declaration.seed if declaration else None,
            generators,
            replay=(replay.world_seed, replay.generated_inputs) if replay is not None else None,
        )
        participants = _participants(spec, world, model)
    except Exception as exc:  # noqa: BLE001 - factories and registry callbacks are supplied by the test environment
        setup_error = SimulationHarnessError(f"world setup: {exc}")
    if setup_error is None and before_input is not None:
        await before_input(adapter, world)

    recorder = _Recorder(spec, adapter, world, spec.max_turns or get_config().max_turns, progress)
    agents: list[object] = [adapter] if simulator is None else [adapter, simulator]
    agent_time = 0.0
    harness_error = False
    error: str | None = None
    play_error: Exception | None = setup_error
    try:
        if play_error is None:
            result, play_error = await _play(
                spec.name,
                spec.description,
                agents,
                recorder.script(),
                max_turns=spec.max_turns,
                min_turns=spec.min_turns,
                cache_key=None,
                verbose=None,
                debug=None,
                on_start=recorder.start,
                participants=participants,
            )
            agent_time = result.agent_time
    except asyncio.CancelledError:
        if not keep_dialogue_on_cancel:
            raise
        # SIGINT (asyncio.run turns it into a cancellation; play_timeout_sec sends it through timeout(1)):
        # keep the dialogue played so far, the judge reports it as WARN.
        if (task := asyncio.current_task()) is not None:
            task.uncancel()
        harness_error, error = True, "interrupted (SIGINT or timeout) before the dialogue finished"
        recorder.stop_reason = "harness_error"
    except Exception as exc:  # noqa: BLE001 - the agent under test may raise anything; the transcript records it
        play_error = exc
    if play_error is not None:
        error = _describe(play_error)
        harness_error = isinstance(play_error, SimulationHarnessError)
        recorder.stop_reason = "harness_error" if harness_error else "error"
    total_time = time.perf_counter() - started
    return build_transcript(
        recorder.state,
        scenario=scenario,
        simulhausen_version=__version__,
        checkpoints=recorder.checkpoints,
        snapshots=recorder.snapshots,
        job_starts=recorder.job_starts,
        job_waits=recorder.job_waits,
        condition_waits=recorder.condition_waits,
        world_seed=world.seed,
        generated_inputs=world.generated_inputs,
        stop_reason=recorder.stop_reason,
        injected=recorder.injected,
        harness_error=harness_error,
        error=error,
        total_time=total_time,
        agent_time=agent_time,
        target=redact_target(target),
    )
