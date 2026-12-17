"""The recorded dialogue: ``transcript.json``, Harbor's ``trajectory.json`` and ``transcript.md``.

In a Harbor task the dialogue and its grading run in different phases, often in
different processes: ``play`` talks to the agent under test in the agent phase and the
verifier's ``judge`` grades what was said. ``transcript.json`` is the hand-over between
them, so it carries everything the judge needs to rebuild the
:class:`~simulhausen.ScenarioState`: the messages, the tool executions and RAG references
of every agent turn (``ToolExecution.to_dict()`` and ``MessageReferences``
shapes, so ``has_tool_call`` and the judge's evidence work as in a live run), which
replies the script injected, where the script's checkpoints sat, and how the dialogue
ended.

``trajectory.json`` is the same dialogue in Harbor's ATIF trajectory format (the one
``harbor view`` renders from an agent's ``trajectory.json``), and ``transcript.md`` is for
people.
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any, Final, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, NonNegativeInt, ValidationError, model_validator

from simulhausen._report_locale import ReportMessages
from simulhausen._timing_report import target_timing_lines
from simulhausen.evidence import MessageReferences, ToolExecution
from simulhausen.harbor.paths import TRAJECTORY_FILE, TRANSCRIPT_FILE, TRANSCRIPT_MARKDOWN_FILE
from simulhausen.harbor.spec import WaitConditionSpec  # noqa: TC001 - Pydantic evaluates this annotation
from simulhausen.types import AdapterCapabilities, ScenarioState, TargetCallTiming

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from simulhausen.types import Message

__all__ = [
    "ATIF_VERSION",
    "TRANSCRIPT_FORMAT",
    "AgentTurnRecord",
    "Checkpoint",
    "ScenarioRef",
    "StopReason",
    "Transcript",
    "TranscriptError",
    "TranscriptMessage",
    "build_transcript",
    "read_transcript",
    "remove_play_outputs",
    "trajectory",
    "transcript_markdown",
    "write_json",
    "write_play_outputs",
    "write_text",
]

TRANSCRIPT_FORMAT: Final = "simulhausen-transcript/1"
# A separate format makes older graders reject an export with omitted evidence.
FILTERED_TRANSCRIPT_FORMAT: Final = "simulhausen-filtered-transcript/1"
# Oldest ATIF version with every field written here, so older Harbor viewers read it too.
ATIF_VERSION: Final = "ATIF-v1.6"
AGENT_NAME: Final = "simulhausen"

# Why the dialogue ended. max_turns / goal_achieved: the last step was a proceed that hit
# max_turns or whose simulator reported the goal reached; script_end: the script ran out;
# judge_step: a `judge = true` step; harness_error / error: the run raised (see `error`).
type StopReason = Literal["max_turns", "goal_achieved", "script_end", "judge_step", "harness_error", "error"]


class TranscriptError(Exception):
    """A transcript is missing or cannot be read; the judge reports the scenario as WARN."""


class _Record(BaseModel):
    # Newer writers may add fields; a reader that ignores them keeps working.
    model_config = ConfigDict(extra="ignore")


class ScenarioRef(_Record):
    id: str
    name: str
    description: str


class TranscriptMessage(_Record):
    role: Literal["user", "assistant"]
    content: str
    sender: str | None = None
    recipient: str | None = None
    channel: str | None = None
    kind: Literal["message", "event"] | None = None

    def to_message(self) -> Message:
        return cast("Message", self.model_dump(exclude_none=True))


class AgentTurnRecord(_Record):
    """What one agent message brought besides its text: tool executions and references."""

    message_index: int = Field(ge=0)
    # ToolExecution.to_dict() and MessageReferences.model_dump(mode="json") shapes.
    tools: list[dict[str, Any]] = Field(default_factory=list)
    references: list[dict[str, Any]] = Field(default_factory=list)
    capabilities: AdapterCapabilities | None = None


class WorldSnapshot(_Record):
    """One named observation at a script index. Its value is frozen at capture time."""

    name: str
    reader: str
    step: NonNegativeInt
    value: JsonValue


class JobWait(_Record):
    name: str
    step: NonNegativeInt
    status: Literal["completed", "pending", "failed", "unavailable"]
    error: str | None = None


class JobStart(_Record):
    name: str
    registration: str
    step: NonNegativeInt


class ConditionWait(_Record):
    condition: WaitConditionSpec
    step: NonNegativeInt
    message_count: NonNegativeInt
    status: Literal["matched", "timed_out", "unavailable"]
    samples: NonNegativeInt = 0
    observed: JsonValue = None
    error: str | None = None


class Checkpoint(_Record):
    """A ``judge = { criteria }`` or ``check`` step: where in the dialogue it was reached.

    ``step`` is the 0-based index of the step in the scenario's ``script``; the judge
    phase takes its criteria or check from the scenario file by that index and grades the
    first ``message_count`` messages.
    """

    kind: Literal["judge", "check"]
    step: int = Field(ge=0)
    message_count: int = Field(ge=0)


class Transcript(_Record):
    """``transcript.json``: the dialogue ``play`` recorded, as ``judge`` reads it back."""

    format: Literal["simulhausen-transcript/1", "simulhausen-filtered-transcript/1"] = TRANSCRIPT_FORMAT
    simulhausen_version: str
    scenario: ScenarioRef
    thread_id: str
    messages: list[TranscriptMessage] = Field(default_factory=list)
    agent_turns: list[AgentTurnRecord] = Field(default_factory=list)
    # Indices of the assistant messages the script wrote (`agent = "text"`, an assistant
    # `message`) rather than the agent under test; reply checks skip them.
    injected: list[NonNegativeInt] = Field(default_factory=list)
    checkpoints: list[Checkpoint] = Field(default_factory=list)
    snapshots: list[WorldSnapshot] = Field(default_factory=list)
    job_starts: list[JobStart] = Field(default_factory=list)
    job_waits: list[JobWait] = Field(default_factory=list)
    condition_waits: list[ConditionWait] = Field(default_factory=list)
    world_seed: int | None = None
    generated_inputs: dict[str, JsonValue] = Field(default_factory=dict)
    # Agent turns played (ScenarioState.current_turn).
    turns: int = Field(default=0, ge=0)
    stop_reason: StopReason
    harness_error: bool = False
    error: str | None = None
    total_time: float = 0.0
    agent_time: float = 0.0
    target_calls: list[TargetCallTiming] = Field(default_factory=list)
    # The target with secrets removed (see targets.redact_target).
    target: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _indices_in_range(self) -> Self:
        for turn in self.agent_turns:
            if not self._is_assistant(turn.message_index):
                raise ValueError(f"agent_turns: message {turn.message_index} is not an agent message")
        for index in self.injected:
            if not self._is_assistant(index):
                raise ValueError(f"injected: message {index} is not an agent message")
        for checkpoint in self.checkpoints:
            if checkpoint.message_count > len(self.messages):
                raise ValueError(f"checkpoints: message_count {checkpoint.message_count} is past the dialogue")
        for wait in self.condition_waits:
            if wait.message_count > len(self.messages):
                raise ValueError(f"condition_waits: message_count {wait.message_count} is past the dialogue")
        return self

    def _is_assistant(self, index: int) -> bool:
        return index < len(self.messages) and self.messages[index].role == "assistant"

    @property
    def finished(self) -> bool:
        """The dialogue was played to its end (no harness failure, no runtime error)."""
        return not self.harness_error and self.stop_reason != "error"

    def to_state(
        self,
        limit: int | None = None,
        *,
        name: str | None = None,
        description: str | None = None,
        before_step: int | None = None,
    ) -> ScenarioState:
        """The dialogue as a :class:`ScenarioState`, cut to the first ``limit`` messages.

        Agent messages get their tool executions and references back through
        ``add_agent_message``, so tool turns and the judge's evidence match the live run.
        ``name`` and ``description`` replace the scenario text the transcript recorded (the
        judge passes its own scenario file's). Raises :class:`TranscriptError` for tool or
        reference records Simulhausen cannot read.
        """
        messages = self.messages if limit is None else self.messages[:limit]
        state = ScenarioState(
            thread_id=self.thread_id,
            name=self.scenario.name if name is None else name,
            description=self.scenario.description if description is None else description,
            _opaque_tool_activity=any(before_step is None or start.step < before_step for start in self.job_starts),
        )
        turns = {turn.message_index: turn for turn in self.agent_turns}
        for index, message in enumerate(messages):
            if message.role == "user":
                state.messages.append(message.to_message())
                continue
            turn = turns.get(index)
            try:
                tools = [ToolExecution.from_dict(tool) for tool in turn.tools] if turn else None
                references = [MessageReferences.model_validate(ref) for ref in turn.references] if turn else None
            except (TypeError, ValueError, KeyError, AttributeError):
                raise TranscriptError(
                    f"agent message {index} has a tool or reference record Simulhausen cannot read"
                ) from None
            state.add_agent_message(
                message.content, tools=tools, references=references, capabilities=turn.capabilities if turn else None
            )
            state.messages[-1] = message.to_message()
        played = sum(1 for message in messages if message.role == "assistant")
        state.current_turn = self.turns if limit is None else min(self.turns, played)
        return state


def _plain(value: Any) -> Any:
    """``value`` as plain JSON data; anything JSON cannot hold becomes its ``str``."""
    return json.loads(json.dumps(value, default=str))


def build_transcript(
    state: ScenarioState | None,
    *,
    scenario: ScenarioRef,
    simulhausen_version: str,
    checkpoints: Sequence[Checkpoint],
    stop_reason: StopReason,
    snapshots: Sequence[WorldSnapshot] = (),
    job_starts: Sequence[JobStart] = (),
    job_waits: Sequence[JobWait] = (),
    condition_waits: Sequence[ConditionWait] = (),
    world_seed: int | None = None,
    generated_inputs: dict[str, JsonValue] | None = None,
    injected: Sequence[int] = (),
    harness_error: bool = False,
    error: str | None = None,
    total_time: float = 0.0,
    agent_time: float = 0.0,
    target: dict[str, Any] | None = None,
) -> Transcript:
    """Record a played dialogue; ``state`` is ``None`` when the run broke before it began."""
    messages: list[TranscriptMessage] = []
    turns: dict[int, AgentTurnRecord] = {}
    thread_id = ""
    current_turn = 0
    if state is not None:
        thread_id = state.thread_id
        current_turn = state.current_turn
        messages = [TranscriptMessage(**m) for m in state.messages]
        for index, capabilities in state._tool_visibility.items():
            turns[index] = AgentTurnRecord(message_index=index, capabilities=capabilities)
        for tool in state.tool_executions:
            # The runner records which agent message brought each execution.
            if (index := state._origins.get(id(tool))) is not None:
                turns.setdefault(index, AgentTurnRecord(message_index=index)).tools.append(_plain(tool.to_dict()))
        for ref in state.references:
            if (index := state._origins.get(id(ref))) is not None:
                # meta_data may hold anything (bytes, custom objects): the same fallback as the tools.
                reference = _plain(ref.model_dump())
                turns.setdefault(index, AgentTurnRecord(message_index=index)).references.append(reference)
    return Transcript(
        simulhausen_version=simulhausen_version,
        scenario=scenario,
        thread_id=thread_id,
        messages=messages,
        agent_turns=[turns[index] for index in sorted(turns)],
        target_calls=list(state.target_calls) if state else [],
        injected=list(injected),
        checkpoints=list(checkpoints),
        snapshots=list(snapshots),
        job_starts=list(job_starts),
        job_waits=list(job_waits),
        condition_waits=list(condition_waits),
        world_seed=world_seed,
        generated_inputs=generated_inputs or {},
        turns=current_turn,
        stop_reason=stop_reason,
        harness_error=harness_error,
        error=error,
        total_time=total_time,
        agent_time=sum(call.elapsed_ns for call in state.target_calls) / 1e9
        if state and state.target_calls
        else agent_time,
        target=target,
    )


def read_transcript(path: Path) -> Transcript:
    """Read ``transcript.json``; raises :class:`TranscriptError` saying why it cannot be used."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise TranscriptError(
            f"no transcript at {path}: the agent phase did not run, or failed before the dialogue started "
            "(see the agent logs)"
        ) from None
    except OSError as exc:
        raise TranscriptError(f"cannot read the transcript {path}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise TranscriptError(f"the transcript {path} is not UTF-8: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TranscriptError(f"the transcript {path} is not valid JSON: {exc}") from exc
    found = data.get("format") if isinstance(data, dict) else None
    if found not in (TRANSCRIPT_FORMAT, FILTERED_TRANSCRIPT_FORMAT):
        raise TranscriptError(f"{path} is not a {TRANSCRIPT_FORMAT} transcript (format: {found!r})")
    try:
        transcript = Transcript.model_validate(data)
    except ValidationError as exc:
        raise TranscriptError(f"the transcript {path} is malformed: {exc}") from exc
    if transcript.format == TRANSCRIPT_FORMAT:
        transcript.to_state()  # surface unreadable tool records before grading
    return transcript


# -- Harbor trajectory ---------------------------------------------------------


def _tool_status(tool: ToolExecution) -> str:
    return "paused" if tool.is_paused else "error" if tool.tool_call_error else "success"


def trajectory(transcript: Transcript) -> dict[str, Any]:
    """The dialogue as a Harbor ATIF trajectory: one ``user``, ``agent`` or ``system`` step per message.

    Replies of the agent under test are ``agent`` steps; one lists the tool executions of
    its turn as ``tool_calls`` with their results as the ``observation``. Replies the
    script injected are ``system`` steps with ``injected`` and ``role`` in their
    ``extra``. Each step's ``extra`` holds the message index and the status of each call
    (``success``, ``error`` or ``paused``).
    """
    return _trajectory(transcript)


def _trajectory(
    transcript: Transcript, *, project: Callable[[dict[str, Any]], dict[str, Any]] | None = None
) -> dict[str, Any]:
    turns = {turn.message_index: turn for turn in transcript.agent_turns}
    injected = set(transcript.injected)
    steps: list[dict[str, Any]] = []
    for index, message in enumerate(transcript.messages):
        extra: dict[str, Any] = {
            "message_index": index,
            **message.model_dump(exclude={"role", "content"}, exclude_none=True),
        }
        source = "user" if message.role == "user" else "agent"
        if index in injected:
            # ATIF knows only system, user and agent steps. The script wrote this reply, not the
            # agent under test, so it becomes a system step; extra keeps that the dialogue showed
            # it as an assistant message.
            source = "system"
            extra.update(injected=True, role="assistant")
        step: dict[str, Any] = {"step_id": len(steps) + 1, "source": source, "message": message.content}
        turn = turns.get(index)
        if turn is not None and turn.tools:
            calls: list[dict[str, Any]] = []
            results: list[dict[str, Any]] = []
            status: dict[str, str] = {}
            for number, record in enumerate(turn.tools):
                tool = ToolExecution.from_dict(record)
                call_id = tool.tool_call_id or f"call_{index}_{number}"
                calls.append(
                    {
                        "tool_call_id": call_id,
                        "function_name": tool.tool_name or "unknown",
                        "arguments": tool.tool_args if isinstance(tool.tool_args, dict) else {},
                    }
                )
                results.append({"source_call_id": call_id, "content": tool.result})
                status[call_id] = _tool_status(tool)
            step["tool_calls"] = calls
            step["observation"] = {"results": results}
            extra["tool_status"] = status
        step["extra"] = extra
        steps.append(step)
    if not steps:
        # ATIF needs at least one step; a run that broke before the first message gets a system note.
        note = "no dialogue was recorded" + (f": {transcript.error}" if transcript.error else "")
        steps.append({"step_id": 1, "source": "system", "message": note})
    agent: dict[str, Any] = {"name": AGENT_NAME, "version": transcript.simulhausen_version}
    if transcript.target is not None:
        agent["extra"] = {"target": transcript.target}
    document: dict[str, Any] = {"schema_version": ATIF_VERSION}
    if transcript.thread_id:
        document["session_id"] = transcript.thread_id
    document = {
        **document,
        "agent": agent,
        "steps": steps,
        "notes": "simulhausen scenario dialogue: user steps come from the user simulator or the script, "
        "agent steps from the agent under test, system steps are replies the script injected",
        "final_metrics": {"total_steps": len(steps)},
        "extra": {
            "scenario": transcript.scenario.model_dump(),
            "turns": transcript.turns,
            "stop_reason": transcript.stop_reason,
            "harness_error": transcript.harness_error,
            "error": transcript.error,
        },
    }

    # ATIF observations are text. Filter fields while results still have their JSON structure.
    if project is not None:
        document = project(document)
    for step in document["steps"]:
        for result in step.get("observation", {}).get("results", []):
            value = result["content"]
            if value is not None and not isinstance(value, str):
                result["content"] = json.dumps(value, ensure_ascii=False)
    return document


# -- markdown ------------------------------------------------------------------


def transcript_markdown(transcript: Transcript, outcome: str | None = None, *, locale: str = "en") -> str:
    """The dialogue for people; ``outcome`` (markdown, e.g. the verdicts) goes above it."""
    return _transcript_markdown(transcript, outcome, ReportMessages(locale))


def _transcript_markdown(transcript: Transcript, outcome: str | None, msg: ReportMessages) -> str:
    scenario = transcript.scenario
    lines = [
        f"# {scenario.name}",
        "",
        scenario.description,
        "",
        f"- {msg('Scenario')}: `{scenario.id}`",
        "- " + msg("Turns: {turns}, stop reason: `{reason}`", turns=transcript.turns, reason=transcript.stop_reason),
        "- "
        + msg(
            "Time: {total:.1f}s ({agent:.1f}s in the agent)", total=transcript.total_time, agent=transcript.agent_time
        ),
    ]
    if transcript.error:
        error = msg("Error (harness)") if transcript.harness_error else msg("Error")
        lines.append(f"- {error}: {transcript.error}")
    if outcome:
        lines += ["", outcome.rstrip()]
    lines.extend(target_timing_lines(transcript.target_calls, msg))
    lines += ["", "## " + msg("Dialogue"), ""]
    if not transcript.messages:
        lines += [f"_{msg('No messages were recorded.')}_", ""]
    turns = {turn.message_index: turn for turn in transcript.agent_turns}
    injected = set(transcript.injected)
    marks: dict[int, list[Checkpoint]] = {}
    for checkpoint in transcript.checkpoints:
        marks.setdefault(checkpoint.message_count, []).append(checkpoint)
    waits: dict[int, list[ConditionWait]] = {}
    for wait in transcript.condition_waits:
        waits.setdefault(wait.message_count, []).append(wait)
    for index in range(len(transcript.messages) + 1):
        lines += [
            "> " + msg("checkpoint: script[{step}] ({kind})", step=c.step, kind=c.kind) + "\n"
            for c in marks.get(index, [])
        ]
        lines += [
            "> " + msg("checkpoint: script[{step}] (wait_condition: {status})", step=w.step, status=w.status) + "\n"
            for w in waits.get(index, [])
        ]
        if index == len(transcript.messages):
            break
        message = transcript.messages[index]
        speaker = msg("User") if message.role == "user" else msg("Agent")
        if message.sender is not None:
            event = f" {msg('event')}" if message.kind == "event" else ""
            speaker = f"{message.sender} → {message.recipient} ({message.channel}{event})"
        if index in injected:
            speaker += " " + msg("(injected by the script)")
        lines += [f"**{speaker}**", "", message.content, ""]
        if (turn := turns.get(index)) and turn.tools:
            calls = [ToolExecution.from_dict(record) for record in turn.tools]
            listed = ", ".join(f"`{tool.tool_name or msg('unknown')}` ({_tool_status(tool)})" for tool in calls)
            lines += [f"_{msg('Tools')}: {listed}_", ""]
    return "\n".join(lines).rstrip() + "\n"


def write_text(path: Path, text: str) -> None:
    """Write ``text`` as UTF-8 with LF line ends, whatever the locale and the platform."""
    path.write_text(text, encoding="utf-8", newline="\n")


def write_json(path: Path, payload: object) -> None:
    """Write ``payload`` as JSON, atomically: play rewrites its transcript after every step,
    and a kill in the middle of a write must leave the previous version, not half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    write_text(partial, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    os.replace(partial, path)


def write_play_outputs(out_dir: Path, transcript: Transcript, *, locale: str = "en") -> None:
    """Write ``transcript.json``, ``trajectory.json`` and ``transcript.md`` into ``out_dir``."""
    msg = ReportMessages(locale)
    write_json(out_dir / TRANSCRIPT_FILE, transcript.model_dump(mode="json"))
    write_json(out_dir / TRAJECTORY_FILE, trajectory(transcript))
    write_text(out_dir / TRANSCRIPT_MARKDOWN_FILE, _transcript_markdown(transcript, None, msg))


def remove_play_outputs(out_dir: Path) -> None:
    """Delete what an earlier ``play`` wrote into ``out_dir``, so a judge never grades an old dialogue as new."""
    for name in (TRANSCRIPT_FILE, TRAJECTORY_FILE, TRANSCRIPT_MARKDOWN_FILE):
        (out_dir / name).unlink(missing_ok=True)
