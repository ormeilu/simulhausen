# Adapter evidence and tool checks

The adapter records what crossed its observation boundary. A completed tool record can verify
`tool_called` or `tools_in_order`. Any recorded request, including an errored or paused call, fails
`tool_not_called`. If no matching evidence was seen, the verdict depends on coverage of the relevant
turns. With partial or missing coverage the check is inconclusive. The same rules apply to saved
transcripts, including older transcripts without coverage fields. A failed check still fails the
scenario when another check is inconclusive.

The matrix lists the sources inspected by the built-ins. Tool coverage is **partial** unless stated
otherwise. Returned model usage depends on the framework or server supplying it. The target-call
boundary is live for every adapter. HTTP adapters also record the POST operation and attempt number
before waiting for a response. These events omit hostnames, tenant identifiers, headers and bodies. To record live nested model or tool operations, instrument the
target with `simulhausen.event_span` in the same process as the attempt. Framework-returned evidence
becomes available when the turn completes.

| Adapter | Tool requests and completed executions | Model calls and nested agents |
| --- | --- | --- |
| Agno Python | Reads run tools, recursively including team members and workflow step runs. A native single-agent `RunOutput` on the first attempt covers its completed executions. Requests remain partial. | Run metrics when supplied. Nested member and step runs when returned. |
| AG2 | Pairs tool calls with tool response events in the conversation. | Event usage when supplied. Calls concealed inside a tool are outside the event log. |
| Microsoft Agent Framework | Pairs function contents with their results. | Usage details and participant outputs from orchestration events. |
| AutoGen | Reads requests and execution events from the response or team. | Event usage, plus swarm handoffs and tools reported by teammates. |
| CAMEL | Reads executed records and pending external calls in the chat response. | Reported step usage. |
| Claude Agent SDK | Matches tool-use blocks and tool results, including SDK-reported child messages. | Result usage and costs when supplied. Subagent tool blocks can be observed independently of the final reply. |
| CrewAI | Collects tool completions and errors from the event bus. Requests without these events may be absent. | Kickoff metrics and tool events from crew members or flow steps. |
| DSPy | Reads ReAct history and trajectory when available. Other modules may report no calls. | Usage when DSPy tracking is enabled. |
| Google ADK | Pairs function call and response events and uses callbacks when the runner supports them. | Event usage, reported subagent transfers and agent tools. |
| Haystack | Pairs tool calls and results in returned chat messages. | Message usage and agent tools emitted by a pipeline. |
| LangChain, LangGraph and Deep Agents (Python) | Pairs tool messages with calls and reads reported nested graph messages. | Usage from model messages. Supervisors and subagents are visible where the graph emits their messages. |
| LlamaIndex | Reads workflow tool calls and results from events. | Workflow usage and agent handoffs when emitted. |
| OpenAI Agents SDK | Pairs run items with tool results and records approvals and handoffs. | Run usage and tools of reported handoff agents. |
| Pydantic AI | Pairs tool calls, retry prompts and returns in new messages. | Run usage. Structured output internals and tools hidden inside another agent's function can be outside this evidence. |
| smolagents | Reads requested tool calls and records the tools invoked by instrumented agents. | Step usage, managed-agent calls and their tools. |
| Strands | Pairs tool uses and results and reads graph or swarm node output. | Request usage, node usage and reported agent handoffs. |
| AgentOS HTTP | Reads returned run tools or completion events, including nested responses when sent by the server. | Server metrics and reported team or workflow results. |
| OpenAI Chat HTTP | Reads requests from `tool_calls`. Completed executions are unavailable. | Response usage and one HTTP model request when reported. |
| OpenAI Responses HTTP | Reads returned function calls and server-side tool outcomes when present. | Response usage and one HTTP model request when reported. |
| A2A HTTP | No tool evidence from the supported reply and task shapes. | Reply, artifacts and task state exposed by the A2A endpoint. |
| LangGraph HTTP | Pairs calls and results returned in the graph's message state. | Usage from returned AI messages. Server internals depend on its output. |
| Custom Python | No coverage by default. Supply `AdapterCapabilities` and return `AgentTurn.tools` for witnessed calls. | Optional `AgentTurn.usage` and instrumented nested events. |

Registered background jobs use the world registry and expose status through `Job.status`, with optional
result evidence from `Job.collect`. The timer and job APIs do not infer server-side model or tool traces.
Starting a background job leaves tool coverage incomplete from that step onward.
Use captured ledger or database state when the question concerns effects beyond an adapter's observation
boundary.

## Custom adapter contract

Set coverage on an `AgentAdapter` subclass or pass it to `function_adapter`. Use a turn-level override
when the evidence differs by response. Declare complete request coverage only if the log includes
unsuccessful and paused requests. Declare complete execution coverage only if an empty log can rule out
successful executions for the entire observed turn.

```python
import simulhausen as sim

adapter = sim.function_adapter(
    respond_with_all_tools,
    capabilities=sim.AdapterCapabilities(tool_requests="complete", tool_executions="complete"),
)
```

The [custom adapter contract](../tests/test_scenario_sdk.py) exercises complete logs, reply-only targets,
partial logs with positive, failed and paused observations, turn overrides, legacy transcripts and
regrading from saved evidence. The [framework contracts](../tests/contract) use real framework libraries
with scripted models. Run one using `uv run just contract <framework>`, or all overlays using
`uv run just contract-all`.

### Run the contract against your own adapter

Install the SDK in the application that owns the adapter. Point the adapter at a scripted
target with known replies and tool outcomes. The same helper drives the built-in AG2
contract through the normal scenario runner. No model or Simulhausen checkout is required.

```python
import pytest

from simulhausen.testing import ContractTurn, check_adapter_contract


@pytest.mark.asyncio
async def test_order_desk_adapter(scripted_order_desk_adapter):
    await check_adapter_contract(scripted_order_desk_adapter, [
        ContractTurn("Find order 7", "Order 7 shipped", (("lookup_order", "success"),)),
        ContractTurn("What was its number?", "7", ()),
    ])
```

Supply the adapter as a fixture in your own test suite. Set the expected reply to the
scripted response. Omit the calls argument for a reply-only integration, or list the
expected observations in order, including duplicates and `error` or `paused` outcomes.
An empty tuple checks that this turn reports no calls. It does not certify complete
visibility into the target. Call the helper twice with the same adapter and different
prompts to test session isolation. Run it with the rest of the project's pytest tests.
