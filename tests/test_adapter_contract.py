import pytest
from agno.models.response import ToolExecution

from simulhausen import AgentInput, AgentTurn, function_adapter
from simulhausen.testing import ContractTurn, check_adapter_contract


async def test_contract_uses_runner_history_and_starts_a_fresh_attempt() -> None:
    sessions: list[str] = []

    async def target(request: AgentInput) -> AgentTurn:
        sessions.append(request.thread_id)
        calls = [ToolExecution(tool_name="lookup")] if len(request.messages) == 1 else []
        return AgentTurn(f"{len(request.messages)}: {request.last_new_user_message_str()}", tools=calls)

    adapter = function_adapter(target)
    start = ContractTurn("hello", "1: hello", (("lookup", "success"),))
    await check_adapter_contract(adapter, [start, ContractTurn("again", "3: again", ())])
    await check_adapter_contract(adapter, [start])
    assert sessions[0] == sessions[1] != sessions[2]


@pytest.mark.parametrize(
    ("expected", "error"),
    [
        (ContractTurn("query", "different"), "Turn 1 reply"),
        (ContractTurn("query", "ok", (("lookup", "success"),)), "Turn 1 tool observations"),
        (ContractTurn("query", "ok", ()), "Turn 1 tool observations"),
    ],
)
async def test_contract_reports_turn_and_preserves_errored_calls(expected: ContractTurn, error: str) -> None:
    adapter = function_adapter(
        lambda _: AgentTurn("ok", tools=[ToolExecution(tool_name="lookup", tool_call_error=True)])
    )
    with pytest.raises(AssertionError, match=error):
        await check_adapter_contract(adapter, [expected])
    await check_adapter_contract(adapter, [ContractTurn("query", "ok", (("lookup", "error"),))])


async def test_empty_contract_does_not_pass() -> None:
    with pytest.raises(ValueError, match="at least one turn"):
        await check_adapter_contract(function_adapter(lambda _: "ok"), [])
