# Choosing a model provider

Choose the target adapter and the helper models separately. For example, a test can call a LangGraph agent
in process, simulate a user through an OpenAI-compatible endpoint and grade the conversation through Anthropic.
A fixed script with deterministic checks needs no model.

## Start with the base package

This test runs with just `simulhausen`. It records the tool result as JSON and checks the actual call.

```python
import asyncio
import simulhausen as sim


def support(turn: sim.AgentInput) -> sim.AgentTurn:
    return sim.AgentTurn(
        content="Your order ships on Friday.",
        tools=[sim.ToolExecution(tool_name="lookup", tool_args={"order": 7}, result={"day": "Friday"})],
    )


def checked(state: sim.ScenarioState) -> None:
    assert state.has_tool_call("lookup")
    assert state.tool_calls("lookup").last.output == {"day": "Friday"}


async def main() -> None:
    result = await sim.run(
        "Order status",
        "Find the shipping date for order 7.",
        [sim.function_adapter(support)],
        [sim.user("When will order 7 ship?"), sim.agent(), checked],
    )
    assert result.success, result.failure_summary()


asyncio.run(main())
```

For tests of missing calls, declare what the adapter can observe. A partial trace cannot establish that a
tool never ran. See [adapter evidence](adapter-evidence.md).

## Use HTTP for the helpers

Install `simulhausen[http]` and pass a provider to each helper, or set a shared default through
`sim.configure(model=...)`. The helper calls go directly to the configured endpoints. The API keys belong
in the environment of the process that makes the calls.

```python
import os
import simulhausen as sim

simulator = sim.UserSimulatorAgent(model=sim.OpenAIChatModel("gpt-4.1-mini"))
judge = sim.JudgeAgent(
    criteria=["The agent answers with the shipping date from the order lookup."],
    model=sim.AnthropicModel(os.environ["JUDGE_MODEL_ID"]),
)
```

| Python | Scenario field or CLI `--model` | Configuration |
| --- | --- | --- |
| `sim.OpenAIChatModel("model-id")` | `http-openai:model-id` | `OPENAI_API_KEY`, optional `OPENAI_BASE_URL` including the API prefix such as `/v1` |
| `sim.AnthropicModel("model-id")` | `http-anthropic:model-id` | `ANTHROPIC_API_KEY`, optional `ANTHROPIC_BASE_URL` before `/v1/messages` |

An explicit `OpenAIChatModel(..., base_url=...)` uses only an explicit `api_key=` and can call an
unauthenticated local server. A base URL set through the environment uses the key from that environment.
Configure these variables only in a trusted process. Never put credentials into model IDs or scenario files.

Chat Completions needs [JSON schema output](https://developers.openai.com/api/docs/guides/structured-outputs).
The Messages provider uses a [forced tool call](https://platform.claude.com/docs/en/agents-and-tools/tool-use/implement-tool-use)
for structured replies. Simulhausen validates the reply and retries a malformed answer up to twice. If a
backend can only generate text, supply a separate `parser_model` that supports structured responses. The parser
receives the fenced model answer and the requested schema. It does not get the target's tools. Pair two
`ModelProvider` implementations or two Agno models in the same helper. Each helper can use a different pair.

## Connect another provider

Implement `id` and an asynchronous `generate` method. No inheritance or registration is necessary. A provider
may return a schema instance, a dictionary or a JSON string for structured requests. For plain requests
return a string. This offline provider illustrates a single simulated turn.

```python
import simulhausen as sim


class ScriptedUser:
    id = "shipping-question-v1"

    async def generate(self, request: sim.ModelRequest) -> sim.ModelResponse:
        assert request.output_schema is sim.UserTurn
        return sim.ModelResponse({"message": "When will order 7 ship?", "goal_achieved": False})


simulator = sim.UserSimulatorAgent(model=ScriptedUser())
```

A production provider sends `request.instructions` as system instructions, then `request.history` in order,
then `request.prompt` as user input. Preserve the boundaries around untrusted evidence. Return optional
`usage=sim.Usage(...)` separately from the target's usage. Use a stable, non-secret ID that changes when
the endpoint, model or answer settings change. The response cache also distinguishes provider classes.

The judge sends the complete dialogue to providers without tool support, including the two HTTP providers.
To use long-transcript discovery, declare `supports_tools = True`, run only the callables in
`request.tools`, enforce `request.tool_call_limit` and return the final structured answer. The optional
numeric grade reads the full dialogue. Calibrate thresholds again when changing graders.

## Migrating from 0.6.0

- Projects using Agno objects or existing model strings such as `openai:`, `openai-chat:` and `anthropic:`
  should install `simulhausen[agno]` and their provider SDK. The old names still select Agno. New HTTP
  names explicitly select the direct backend. For both integrations use `simulhausen[agno,http]`.
- For custom adapters, create `sim.ToolExecution` and `sim.MessageReferences`. The SDK accepts native Agno
  records at runtime and normalizes them. Use `sim.ToolExecution.model_validate(native)` when a typed
  constructor expects a portable record. Access metrics as a mapping, e.g. `tool.metrics["duration"]`
  when present. Pass the object stored in `state.tool_executions` or `state.references` to `state.turn_of`.
- Old transcript and report data can be replayed without Agno. Structured tool results stay structured
  in the transcript. Harbor ATIF observations encode them as JSON text after export filters run.
- Harbor export selects HTTPX for explicit direct model strings. Older strings keep the Agno dependency.
  For a model supplied only at runtime, include its dependencies in the image. With custom `--pip`
  flags, use `--pip httpx` for direct HTTP or `--pip 'agno>=3.0,<4' --pip anthropic` for Agno and Anthropic.
  Include target dependencies too. Set `--env ANTHROPIC_API_KEY` for a verifier using Anthropic.
  A separately provisioned runner or image needs its own dependencies.
