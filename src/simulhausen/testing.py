"""Contract checks shared by built-in adapter tests and third-party adapter authors."""

from collections.abc import Sequence
from dataclasses import dataclass

from simulhausen.runner import run
from simulhausen.script import ScriptStep, agent, user
from simulhausen.types import AgentAdapter, ScenarioResult, ScenarioState, ToolCallStatus


@dataclass(frozen=True)
class ContractTurn:
    """One exchange with a scripted target. Calls are the observations expected on this turn."""

    prompt: str
    reply: str
    calls: tuple[tuple[str, ToolCallStatus], ...] | None = None

    def _verify(self, state: ScenarioState) -> None:
        turn = state.current_turn - 1
        actual = state.last_agent_message_str()
        if actual != self.reply:
            raise AssertionError(f"Turn {turn + 1} reply: expected {self.reply!r}, recorded {actual!r}")
        if self.calls is not None:
            calls = tuple((call.name, call.status) for call in state.tool_calls(turn=turn, include_errors=True))
            if calls != self.calls:
                raise AssertionError(f"Turn {turn + 1} tool observations: expected {self.calls!r}, recorded {calls!r}")


async def check_adapter_contract(
    adapter: AgentAdapter, turns: Sequence[ContractTurn], *, name: str = "Adapter contract"
) -> ScenarioResult:
    """Exercise an adapter through the SDK runner, preserving its conversation across turns.

    Supply a local, scripted target with known outputs. Each invocation starts a new
    attempt. Reply mismatches, missing calls or unexpected calls raise AssertionError.
    calls=() expects an empty observed log, not proof that no hidden tool was executed.
    """
    if not turns:
        raise ValueError("An adapter contract needs at least one turn")
    script: list[ScriptStep] = []
    for turn in turns:
        script.extend([user(turn.prompt), agent(), turn._verify])
    return await run(name, "Check the adapter against a scripted target.", [adapter], script)
