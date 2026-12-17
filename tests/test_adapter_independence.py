"""Adapters must also work in a process where the extras are unavailable."""

import subprocess
import sys
from textwrap import dedent
from unittest.mock import AsyncMock, Mock

import pytest

import simulhausen as sim
from simulhausen.evidence import MessageReferences, ToolExecution


def _run_isolated(code: str) -> None:
    # Other tests import real Agno classes, so blocking imports in pytest itself
    # would leave already imported classes available to the adapters.
    subprocess.run([sys.executable, "-c", dedent(code)], check=True)


def test_plain_and_framework_targets_without_agno_or_httpx() -> None:
    _run_isolated(
        """
        import asyncio
        import sys

        sys.modules["agno"] = sys.modules["httpx"] = None
        import simulhausen as sim
        from simulhausen.evidence import ToolExecution

        class Chat:
            async def ainvoke(self, messages, config):
                return {"role": "assistant", "content": "checking",
                        "tool_calls": [{"id": "1", "name": "lookup", "args": {}}]}

        async def main():
            request = sim.AgentInput(thread_id="t", messages=[{"role": "user", "content": "hello"}])
            echo = sim.function_adapter(lambda msg: msg.last_new_user_message_str())
            assert await echo.call(request) == "hello"
            turn = await sim.langchain_adapter(Chat()).call(request)
            tool, = turn.tools
            assert isinstance(tool, ToolExecution)
            assert tool.tool_name == "lookup" and tool.is_paused

        asyncio.run(main())
        """
    )


def test_missing_extras_explain_what_to_install_at_construction() -> None:
    _run_isolated(
        """
        import sys
        import pytest
        import simulhausen as sim

        assert "agno" not in sys.modules and "httpx" not in sys.modules
        sys.modules["agno"] = sys.modules["httpx"] = None
        with pytest.raises(ImportError) as error:
            sim.agno_adapter(lambda: None)
        assert "pip install 'simulhausen[agno]'" in str(error.value)
        with pytest.raises(ImportError) as error:
            sim.openai_chat_adapter("https://example.test/v1", model="chat")
        assert "pip install 'simulhausen[http]'" in str(error.value)
        """
    )


def test_agentos_returns_portable_evidence_without_agno() -> None:
    _run_isolated(
        """
        import asyncio
        import sys

        sys.modules["agno"] = None
        import httpx
        import simulhausen as sim
        from simulhausen.evidence import MessageReferences, ToolExecution

        def respond(request):
            return httpx.Response(200, json={
                "content": "done",
                "tools": [{"tool_name": "lookup", "result": "found"}],
                "references": [{"query": "q", "references": ["answer"]}],
            })

        adapter = sim.agentos_adapter(
            "https://example.test", agent_id="a", stream=False, transport=httpx.MockTransport(respond)
        )
        request = sim.AgentInput(thread_id="t", messages=[{"role": "user", "content": "hello"}])
        turn = asyncio.run(adapter.call(request))
        assert turn.tools == [ToolExecution(tool_name="lookup", result="found")]
        assert turn.references == [MessageReferences(query="q", references=["answer"])]
        """
    )


async def test_agno_adapter_accepts_native_evidence_when_installed() -> None:
    runs = pytest.importorskip("agno.run.agent")
    messages = pytest.importorskip("agno.models.message")
    responses = pytest.importorskip("agno.models.response")
    output = runs.RunOutput(
        content="done",
        tools=[responses.ToolExecution(tool_name="lookup", result="found")],
        references=[messages.MessageReferences(query="q", references=["answer"])],
    )
    target = Mock(arun=AsyncMock(return_value=output))
    request = sim.AgentInput(thread_id="t", messages=[{"role": "user", "content": "hello"}])
    turn = await sim.agno_adapter(target).call(request)

    assert isinstance(turn, sim.AgentTurn)
    assert turn.tools and isinstance(turn.tools[0], ToolExecution)
    assert (turn.tools[0].tool_name, turn.tools[0].result) == ("lookup", "found")
    assert turn.references == [MessageReferences(query="q", references=["answer"])]
