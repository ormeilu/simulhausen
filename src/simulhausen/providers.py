"""Model calls made by simulation helpers, independent of the target's framework."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from pydantic import BaseModel, ValidationError

from simulhausen.exceptions import SimulationBackendError, SimulationHarnessError
from simulhausen.types import Role, Usage

if TYPE_CHECKING:
    from agno.models.base import Model as AgnoModel
else:
    # Keep the annotation available to runtime consumers without importing a framework.
    AgnoModel = Any

__all__ = ["Model", "ModelMessage", "ModelProvider", "ModelRequest", "ModelResponse"]


@dataclass(frozen=True)
class ModelMessage:
    """A prior message in the helper's private conversation."""

    role: Role
    content: str

    def get_content_string(self) -> str:
        """Compatibility with callers that read Agno history entries."""
        return self.content


@dataclass(frozen=True)
class ModelRequest:
    """Send instructions first, followed by history and the current user prompt.

    With an output schema the helper expects structured content. A provider
    opting into tools runs the supplied callables itself, respecting the limit.
    """

    prompt: str
    instructions: str | None = None
    output_schema: type[BaseModel] | None = None
    history: tuple[ModelMessage, ...] = ()
    tools: tuple[Callable[..., str], ...] = ()
    tool_call_limit: int | None = None


@dataclass(frozen=True)
class ModelResponse:
    """Text, or a schema instance, mapping or JSON string for structured calls.

    Usage belongs to this helper call and stays separate from target usage.
    """

    content: object
    usage: Usage | None = None


@runtime_checkable
class ModelProvider(Protocol):
    """Pass an implementation as ``model=`` to a helper or to ``configure``.

    The non-secret ``id`` must change with the model, endpoint or any setting
    that changes answers. Set ``supports_tools = True`` to handle transcript
    discovery. Otherwise the judge sends the complete dialogue.
    """

    @property
    def id(self) -> str: ...

    async def generate(self, request: ModelRequest) -> ModelResponse: ...


type Model = ModelProvider | AgnoModel


def as_provider(model: object) -> ModelProvider | None:
    """Recognize custom providers before falling back to the optional Agno path."""
    if not callable(getattr(model, "generate", None)):
        return None
    if not isinstance(model, ModelProvider) or not isinstance(model.id, str) or not model.id.strip():
        raise SimulationHarnessError("ModelProvider.id must be a non-empty, stable string for response caching")
    return model


async def generate(provider: ModelProvider, request: ModelRequest) -> ModelResponse:
    """Call one provider and validate any structured reply against the requested schema."""
    try:
        response = await provider.generate(request)
    except SimulationHarnessError:
        raise
    except Exception as exc:  # noqa: BLE001 - custom providers can raise arbitrary backend exceptions
        # Keep provider exceptions (possibly containing credentials) out of reports.
        raise SimulationBackendError(f"ModelProvider.generate failed ({type(exc).__name__})") from None
    if not isinstance(response, ModelResponse):
        raise SimulationHarnessError("ModelProvider.generate must return a ModelResponse")
    schema = request.output_schema
    content = response.content
    if schema is None or isinstance(content, schema):
        return response
    try:
        parsed = schema.model_validate_json(content) if isinstance(content, str) else schema.model_validate(content)
    except ValidationError:
        # The caller owns retry nudges and the judge's continue/conclude fallback.
        return response
    return replace(response, content=parsed)
