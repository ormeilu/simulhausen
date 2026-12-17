"""simulhausen: local simulation testing for AI agents.

An LLM plays the user and holds a multi-turn dialogue with the agent under
test, then an LLM judge grades the outcome criterion by criterion (passed,
failed or inconclusive, each with its reasoning). No external services: the
helper agents use a configured model provider or an optional Agno model.

The agent under test is an agno agent, team or workflow (``agno_adapter``), an
agent built with another framework and run in the test process (the
``*_adapter`` factories of ``simulhausen.frameworks``: LangChain and LangGraph,
CrewAI, the OpenAI Agents SDK, Google ADK and others), an agent behind an HTTP
API, or any function.

    import simulhausen as sim

    result = await sim.run(
        name="refund request",
        description="The user wants a refund for a duplicated charge.",
        agents=[
            sim.function_adapter(support_agent),
            sim.UserSimulatorAgent(),
            sim.JudgeAgent(criteria=["The agent asks for the order number"]),
        ],
        script=[sim.user("I was charged twice"), sim.agent(), sim.proceed(turns=3), sim.judge()],
    )
    assert result.success, result.failure_summary()

The API follows LangWatch Scenario (Apache-2.0); see NOTICE.
"""

from importlib.metadata import PackageNotFoundError, version

from simulhausen._cache import cache, clear_cache
from simulhausen.adapters import agno_adapter, function_adapter
from simulhausen.agents import JudgeAgent, JudgeVerdict, UserSimulatorAgent, UserTurn
from simulhausen.config import SimulationConfig, configure, get_config
from simulhausen.events import event_span, event_streams
from simulhausen.evidence import MessageReferences, ToolExecution
from simulhausen.evidence_export import EvidenceExportPolicy
from simulhausen.exceptions import (
    MissingEvidence,
    SimulationBackendError,
    SimulationHarnessError,
    SimulationStructuredOutputError,
)
from simulhausen.frameworks.ag2 import ag2_adapter
from simulhausen.frameworks.agent_framework import agent_framework_adapter
from simulhausen.frameworks.autogen import autogen_adapter
from simulhausen.frameworks.camel import camel_adapter
from simulhausen.frameworks.claude_agent import claude_agent_adapter
from simulhausen.frameworks.crewai import crewai_adapter
from simulhausen.frameworks.dspy import dspy_adapter
from simulhausen.frameworks.google_adk import google_adk_adapter
from simulhausen.frameworks.haystack import haystack_adapter
from simulhausen.frameworks.langchain import langchain_adapter
from simulhausen.frameworks.llamaindex import llamaindex_adapter
from simulhausen.frameworks.openai_agents import openai_agents_adapter
from simulhausen.frameworks.pydantic_ai import pydantic_ai_adapter
from simulhausen.frameworks.smolagents import smolagents_adapter
from simulhausen.frameworks.strands import strands_adapter
from simulhausen.http_adapters import (
    a2a_adapter,
    agentos_adapter,
    langgraph_adapter,
    openai_chat_adapter,
    openai_responses_adapter,
)
from simulhausen.http_models import AnthropicModel, OpenAIChatModel
from simulhausen.providers import ModelMessage, ModelProvider, ModelRequest, ModelResponse
from simulhausen.red_team import CrescendoStrategy, GoatStrategy, RedTeamAgent, RedTeamStrategy
from simulhausen.reporting import collector
from simulhausen.runner import run, run_trials
from simulhausen.script import agent, check, fail, judge, message, proceed, reply, send, succeed, user
from simulhausen.trajectory import ExpectedCall, TrajectoryMatch, expect_call, match_trajectory
from simulhausen.types import (
    AdapterCapabilities,
    AgentAdapter,
    AgentInput,
    AgentReturnTypes,
    AgentRole,
    AgentTurn,
    AnswerReference,
    CriterionStatus,
    CriterionVerdict,
    JudgeCall,
    JudgeScore,
    Message,
    Role,
    ScenarioResult,
    ScenarioState,
    ScenarioStatus,
    ToolCall,
    ToolCalls,
    ToolCallStatus,
    TrialsResult,
    Usage,
)
from simulhausen.world import AttemptWorld, Job, JobStatus, WorldRegistry

try:
    __version__ = version("simulhausen")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without metadata
    # Not an X.Y.Z literal on purpose: release-please rewrites those in this file.
    __version__ = "0+unknown"

__all__ = [
    "AdapterCapabilities",
    "AgentAdapter",
    "AgentInput",
    "AgentReturnTypes",
    "AgentRole",
    "AgentTurn",
    "AnswerReference",
    "AnthropicModel",
    "AttemptWorld",
    "CrescendoStrategy",
    "CriterionStatus",
    "CriterionVerdict",
    "EvidenceExportPolicy",
    "ExpectedCall",
    "GoatStrategy",
    "Job",
    "JobStatus",
    "JudgeAgent",
    "JudgeCall",
    "JudgeScore",
    "JudgeVerdict",
    "Message",
    "MessageReferences",
    "MissingEvidence",
    "ModelMessage",
    "ModelProvider",
    "ModelRequest",
    "ModelResponse",
    "OpenAIChatModel",
    "RedTeamAgent",
    "RedTeamStrategy",
    "Role",
    "ScenarioResult",
    "ScenarioState",
    "ScenarioStatus",
    "SimulationBackendError",
    "SimulationConfig",
    "SimulationHarnessError",
    "SimulationStructuredOutputError",
    "ToolCall",
    "ToolCallStatus",
    "ToolCalls",
    "ToolExecution",
    "TrajectoryMatch",
    "TrialsResult",
    "Usage",
    "UserSimulatorAgent",
    "UserTurn",
    "WorldRegistry",
    "__version__",
    "a2a_adapter",
    "ag2_adapter",
    "agent",
    "agent_framework_adapter",
    "agentos_adapter",
    "agno_adapter",
    "autogen_adapter",
    "cache",
    "camel_adapter",
    "check",
    "claude_agent_adapter",
    "clear_cache",
    "collector",
    "configure",
    "crewai_adapter",
    "dspy_adapter",
    "event_span",
    "event_streams",
    "expect_call",
    "fail",
    "function_adapter",
    "get_config",
    "google_adk_adapter",
    "haystack_adapter",
    "judge",
    "langchain_adapter",
    "langgraph_adapter",
    "llamaindex_adapter",
    "match_trajectory",
    "message",
    "openai_agents_adapter",
    "openai_chat_adapter",
    "openai_responses_adapter",
    "proceed",
    "pydantic_ai_adapter",
    "reply",
    "run",
    "run_trials",
    "send",
    "smolagents_adapter",
    "strands_adapter",
    "succeed",
    "user",
]
