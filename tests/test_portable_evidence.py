"""Compatibility of evidence recorded before and after the framework split."""

import json

import pytest
from pydantic import ValidationError

from simulhausen.evidence import MessageReferences, ToolExecution
from simulhausen.types import AdapterCapabilities, AgentTurn, JudgeCall, ScenarioState


def test_legacy_judge_evidence_survives_report_replay() -> None:
    tools = [
        {
            "tool_call_id": "lookup-1",
            "tool_name": "lookup",
            "tool_args": {"order": 7},
            "result": "found",
            "created_at": 123,
            "tool_call_error": False,
            "metrics": {"duration": 0.1, "provider": {"attempt": 2}},
            "trace": {"span": "s1"},
        },
        {"tool_name": "refund", "result": "denied", "tool_call_error": True},
        {"tool_name": "send", "external_execution_required": True, "approval_id": "pending"},
    ]
    refs = [
        {
            "query": "terms",
            "references": ["excerpt", {"content": "policy", "meta_data": {"url": "https://example.org"}}],
            "time": 0.01,
            "source": {"index": "policies"},
        }
    ]
    call = JudgeCall.from_dict(
        {"criteria": ["check"], "messages_count": 1, "tool_executions": tools, "references": refs}
    )
    saved = json.loads(json.dumps(call.to_dict()))
    assert saved["tool_executions"] == tools
    assert saved["references"] == refs
    assert JudgeCall.from_dict(saved) == call

    report = {"messages": [{"role": "assistant", "content": "reply"}], "judge_calls": [saved]}
    state = ScenarioState.from_report(report, 0)
    assert state.tool_executions == call.tool_executions
    assert state.references == call.references
    assert state.tool_call_names() == ["lookup"]
    assert [item.status for item in state.tool_calls(include_errors=True)] == ["success", "error", "paused"]
    assert state.references_text() == "excerpt\n---\npolicy\nSource URL: https://example.org"
    assert not state.has_complete_tool_visibility(requests=True)
    assert not state.has_complete_tool_visibility(requests=False)


@pytest.mark.parametrize("flag", ["requires_confirmation", "requires_user_input", "external_execution_required"])
def test_paused_request_stays_pending_through_normalization_and_rollback(flag: str) -> None:
    record = {"tool_name": "send", flag: True, "approval_id": "pending"}
    state = ScenarioState("thread", "name", "description")
    state.add_agent_message("first", capabilities=AdapterCapabilities("complete", "complete"))
    state.add_agent_message("pending", tools=[record], references=[{"query": "policy"}])

    tool = state.tool_executions[0]
    reference = state.references[0]
    assert tool.to_dict() == record and tool.is_paused
    assert state.turn_of(tool) == state.turn_of(reference) == 1
    assert not state.has_tool_call("send")
    assert not state.has_complete_tool_visibility(requests=False)
    state.rollback_messages_to(1)
    assert state.tool_executions == []
    assert state.references == []
    assert state.turn_of(tool) is state.turn_of(reference) is None
    assert state.has_complete_tool_visibility(requests=False)


@pytest.mark.parametrize("value", [{"rows": [{"order": 7}]}, [0, "paid"], False, 0])
def test_structured_results_are_text_only_in_the_judge_prompt(value: object) -> None:
    record = {"tool_name": "lookup", "result": value}
    tool = ToolExecution.from_dict(record)
    state = ScenarioState("thread", "name", "description", tool_executions=[tool])
    assert state.tool_calls().first.output == value
    assert state.tool_evidence_text().endswith(f"Result:\n{json.dumps(value)}")
    assert tool.to_dict() == record


def test_non_json_result_keeps_the_surrounding_structure() -> None:
    tool = ToolExecution.from_dict({"tool_name": "read", "result": {"data": b"\xff", "count": 1}})
    assert tool.to_dict()["result"] == {"data": "b'\\xff'", "count": 1}


def test_unknown_tool_record_cannot_prove_absence() -> None:
    state = ScenarioState("thread", "name", "description")
    state.add_agent_message(
        "reply",
        tools=[{"tool_name": "lookup"}, {"provider_call": "opaque"}],
        capabilities=AdapterCapabilities("complete", "complete"),
    )
    assert state.tool_call_names() == ["lookup"]
    assert state.tool_executions[1].to_dict() == {"provider_call": "opaque"}
    assert not state.has_complete_tool_visibility(requests=True)
    assert not state.has_complete_tool_visibility(requests=False)


def test_invalid_record_does_not_leave_an_apparently_complete_turn() -> None:
    state = ScenarioState("thread", "name", "description")
    with pytest.raises(ValidationError):
        state.add_agent_message(
            "broken",
            tools=[{"tool_name": "lookup"}, {"tool_name": "send", "metrics": "fast"}],
            capabilities=AdapterCapabilities("complete", "complete"),
        )
    assert state.messages == [] and state.tool_executions == []


def test_native_records_become_portable_at_each_input_boundary() -> None:
    response = pytest.importorskip("agno.models.response")
    message = pytest.importorskip("agno.models.message")
    metrics = pytest.importorskip("agno.metrics")
    functions = pytest.importorskip("agno.tools.function")
    native = response.ToolExecution(
        tool_name="notify",
        tool_args={"recipient": "customer"},
        metrics=metrics.ToolCallMetrics(duration=0.25),
        requires_user_input=True,
        user_input_schema=[functions.UserInputField(name="address", field_type=str)],
        user_feedback_schema=[functions.UserFeedbackQuestion(question="Send?")],
    )
    refs = message.MessageReferences(query="email", references=["contact"], time=0.2)
    turn = AgentTurn("reply", tools=[native], references=[refs])
    state = ScenarioState("thread", "name", "description", tool_executions=[native], references=[refs])
    state.add_agent_message("reply", tools=[native], references=[refs])
    call = JudgeCall(criteria=["check"], tool_executions=[native], references=[refs])

    assert turn.tools is not None and turn.references is not None
    for tool in [*turn.tools, *state.tool_executions, *call.tool_executions]:
        assert isinstance(tool, ToolExecution)
        assert tool.to_dict() == native.to_dict()
        assert response.ToolExecution.from_dict(tool.to_dict()).is_paused
    for ref in [*turn.references, *state.references, *call.references]:
        assert isinstance(ref, MessageReferences)
        assert ref.model_dump(mode="json") == refs.model_dump(mode="json")
    assert JudgeCall.from_dict(json.loads(json.dumps(call.to_dict()))) == call
