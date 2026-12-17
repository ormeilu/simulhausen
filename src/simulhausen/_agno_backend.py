"""Load Agno only for helper calls made with an Agno model."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from simulhausen.exceptions import SimulationHarnessError

if TYPE_CHECKING:
    from agno.agent import Agent as AgnoAgent
    from agno.models.base import Model as AgnoModel
    from agno.run.agent import RunOutput
    from agno.scorer.judge import JudgeScorer as AgnoJudgeScorer

    from simulhausen.providers import Model

_AGNO_REQUIRED = "Pass a ModelProvider or install simulhausen[agno] to use Agno models"


def build_agent(model: Model, **options: Any) -> AgnoAgent:
    try:
        from agno.agent import Agent as AgnoAgent
        from agno.models.message import Message as AgnoMessage
    except ImportError as exc:
        raise SimulationHarnessError(_AGNO_REQUIRED) from exc
    if "additional_input" in options:
        options["additional_input"] = [AgnoMessage(role=m.role, content=m.content) for m in options["additional_input"]]
    return AgnoAgent(model=cast("AgnoModel", model), **options)


def JudgeScorer(**options: Any) -> AgnoJudgeScorer:
    try:
        from agno.scorer.judge import JudgeScorer as AgnoJudgeScorer
    except ImportError as exc:
        raise SimulationHarnessError(_AGNO_REQUIRED) from exc
    return AgnoJudgeScorer(**options)


def run_output(transcript: str) -> RunOutput:
    try:
        from agno.run.agent import RunOutput
    except ImportError as exc:
        raise SimulationHarnessError(_AGNO_REQUIRED) from exc
    return RunOutput(content=transcript)
