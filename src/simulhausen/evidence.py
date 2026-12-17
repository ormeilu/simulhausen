"""Portable tool and retrieval evidence for adapters, reports and replay."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, JsonValue, StrictBool, ValidationError, field_validator, model_validator

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import ValidatorFunctionWrapHandler

__all__ = ["MessageReferences", "ToolExecution"]


class ToolExecution(BaseModel):
    """One tool execution or pending request, with its provider's original metadata.

    The wire names match existing transcripts. Keep provider-specific metrics,
    input schemas and unknown fields as data so replay needs no provider SDK.
    """

    model_config = ConfigDict(hide_input_in_errors=True, extra="allow")

    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_args: dict[str, Any] | None = None
    tool_call_error: StrictBool | None = None
    # Keep structured results intact for field filtering and trajectory exports.
    result: JsonValue = None
    metrics: dict[str, Any] | None = None
    child_run_id: str | None = None
    stop_after_tool_call: bool = False
    created_at: int | None = None

    requires_confirmation: StrictBool | None = None
    confirmed: bool | None = None
    confirmation_note: str | None = None
    requires_user_input: StrictBool | None = None
    user_input_schema: list[dict[str, Any]] | None = None
    user_feedback_schema: list[dict[str, Any]] | None = None
    answered: bool | None = None
    external_execution_required: StrictBool | None = None
    external_execution_silent: bool | None = None
    approval_type: str | None = None
    approval_id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _read_execution(cls, value: Any) -> Any:
        # Native executions serialize their own nested metrics and input types.
        if callable(getattr(value, "to_dict", None)):
            return value.to_dict()
        return value

    @field_validator("result", mode="wrap")
    @classmethod
    def _portable_result(cls, value: Any, validate: ValidatorFunctionWrapHandler) -> JsonValue:
        try:
            return validate(value)
        except ValidationError:
            # Match the transcript writer's fallback for native values such as bytes.
            return json.loads(json.dumps(value, default=str))

    @property
    def is_paused(self) -> bool:
        """A pending request is not evidence that the tool ran."""
        return bool(
            self.requires_confirmation
            or self.requires_user_input
            or self.external_execution_required
            or (self.model_extra or {}).get("is_paused")
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the recorded fields without fabricating absent metadata on replay."""
        return self.model_dump(exclude_unset=True)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ToolExecution:
        return cls.model_validate(data)


class MessageReferences(BaseModel):
    """The query, retrieved passages and optional retrieval time for one message."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="allow", from_attributes=True)

    query: str
    references: list[dict[str, Any] | str] | None = None
    time: float | None = None

    @model_validator(mode="before")
    @classmethod
    def _read_references(cls, value: Any) -> Any:
        # Reading attributes alone would drop other fields on a native model.
        if callable(getattr(value, "model_dump", None)):
            return value.model_dump()
        return value
