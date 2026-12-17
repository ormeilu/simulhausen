"""Project-owned omission rules for shareable reports and attempt evidence."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["EvidenceExportError", "EvidenceExportPolicy"]

_MAX_FIELDS: Final = 32
_MAX_VALUES: Final = 128
_MAX_LITERAL: Final = 4096
_MAX_TEXT: Final = 8 * 1024 * 1024
_MAX_NODES: Final = 100_000
_MAX_DEPTH: Final = 64
_OMITTED: Final = "[omitted]"

_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
_NUMBER = re.compile(r"(?<![\w.+-])[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?!\w|\.\d)")
_BOOLEAN = re.compile(r"\b(?:true|false|True|False)\b")
_ESCAPE = re.compile(r"""\\(?:u[\da-fA-F]{4}|U[\da-fA-F]{8}|x[\da-fA-F]{2}|["'/\\bfnrt])""")
_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}

# Typed envelope values keep their semantics when, for example, a selected
# application field also contains the number 1 or the word "pass".
_CONTROL = frozenset(
    [
        "artifact_dir",
        "attempt_id",
        "format",
        "version",
        "schema_version",
        "simulhausen_version",
        "thread_id",
        "session_id",
        "timestamp",
        "elapsed_s",
        "stream_id",
        "span_id",
        "parent_id",
        "status",
        "stop_reason",
        "role",
        "kind",
        "phase",
        "outcome",
        "source",
        "type",
        "predicate",
        "verdict",
        "revision",
        "declaration_sha256",
        "manifest_sha256",
        "provenance",
    ]
)
_PROVIDER_IDS = frozenset({"approval_id", "child_run_id", "source_call_id", "tool_call_id"})
_SECTIONS = frozenset({"dialogue", "tool_arguments", "verdict_reasoning"})
_MEMBER = re.compile(r"""["']([A-Za-z_][A-Za-z0-9_.-]{0,63})["']\s*:""")
_PAYLOADS = frozenset(
    {
        "arguments",
        "content",
        "expected",
        "generated_inputs",
        "metadata",
        "observed",
        "references",
        "result",
        "target",
        "tool_args",
        "value",
    }
)


# Provider-specific fields may appear next to the standard tool fields.
# Keep the call envelope intact even when a hidden value is e.g. false or 0.
_TOOL_CONTROL = _PROVIDER_IDS | {
    "tool_name",
    "arguments",
    "tool_args",
    "tool_call_error",
    "created_at",
    "stop_after_tool_call",
    "requires_confirmation",
    "confirmed",
    "requires_user_input",
    "answered",
    "external_execution_required",
    "external_execution_silent",
    "is_paused",
}


def _tool_payload(parent: str, member: str) -> bool:
    return parent in {"tools", "tool_executions"} and member not in _TOOL_CONTROL


class EvidenceExportError(ValueError):
    """The configured projection could not produce a shareable export."""


@dataclass(frozen=True, kw_only=True)
class EvidenceExportPolicy:
    """Omit named JSON members and literal echoes of their values from an export."""

    omit_fields: tuple[str, ...] = ()
    omit_sections: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        fields = self.omit_fields
        if not isinstance(fields, (list, tuple)) or len(fields) > _MAX_FIELDS:
            raise EvidenceExportError("omit_fields must be an array of up to 32 field names")
        if any(not isinstance(name, str) or not _FIELD.fullmatch(name) for name in fields):
            raise EvidenceExportError("omit_fields must contain JSON field names of 1 to 64 ASCII characters")
        sections = self.omit_sections
        if not isinstance(sections, (list, tuple)) or any(
            not isinstance(section, str) or section not in _SECTIONS for section in sections
        ):
            raise EvidenceExportError("omit_sections accepts dialogue, tool_arguments, or verdict_reasoning")
        if not fields and not sections:
            raise EvidenceExportError("configure at least one field or section to omit")
        if len(set(fields)) != len(fields) or len(set(sections)) != len(sections):
            raise EvidenceExportError("export policy contains a duplicate name")
        object.__setattr__(self, "omit_fields", tuple(fields))
        object.__setattr__(self, "omit_sections", tuple(sections))

    @classmethod
    def load(cls, path: Path) -> EvidenceExportPolicy:
        """Read a TOML file containing only the `[evidence_export]` settings."""
        try:
            with path.open("rb") as stream:
                raw = stream.read(16 * 1024 + 1)
            if len(raw) > 16 * 1024:
                raise EvidenceExportError("export policy TOML exceeds 16 KiB")
            config = tomllib.loads(raw.decode("utf-8"))
        except (UnicodeError, tomllib.TOMLDecodeError) as exc:
            raise EvidenceExportError("invalid export policy TOML") from exc
        block = config.get("evidence_export")
        if config.keys() != {"evidence_export"} or not isinstance(block, dict):
            raise EvidenceExportError("expected an [evidence_export] table")
        if block.keys() - {"omit_fields", "omit_sections"}:
            raise EvidenceExportError("unknown [evidence_export] setting")
        return cls(**block)

    def _redactor(self) -> _Redactor:
        return _Redactor(self.omit_fields, self.omit_sections)


type _Scalar = str | int | float | bool


def _unescape(text: str) -> str:
    def decode(match: re.Match[str]) -> str:
        value = match[0][1:]
        if len(value) > 1:
            point = int(value[1:], 16)
            return chr(point) if point <= 0x10FFFF else match[0]
        return _ESCAPES.get(value, value)

    decoded = _ESCAPE.sub(decode, text)
    # JSON's escaped astral characters use a pair of UTF-16 surrogate units.
    return decoded.encode("utf-16", "surrogatepass").decode("utf-16", "surrogatepass")


def _decimal(value: str) -> Decimal | None:
    if len(value) > 128:
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


class _Budget:
    def __init__(self) -> None:
        self.nodes = 0
        self.chars = 0

    def add(self, value: object, depth: int) -> None:
        self.nodes += 1
        self.chars += len(value) if isinstance(value, str) else 0
        if self.nodes > _MAX_NODES or self.chars > _MAX_TEXT or depth > _MAX_DEPTH:
            raise EvidenceExportError("evidence export exceeds the payload limit")


class _Redactor:
    """Discover omissions before projecting related files and free-form text."""

    def __init__(self, fields: tuple[str, ...], sections: tuple[str, ...]) -> None:
        self.fields = frozenset(fields)
        self._values: dict[str, _Scalar] = {}
        self._strings: set[str] = set()
        self.sections = frozenset(sections)
        self._numbers: set[Decimal] = set()
        self._booleans: set[str] = set()
        self._identifiers: dict[str, str] = {}

    def observations(self) -> list[_Scalar]:
        """Pass discovered scalars through pytest's private xdist channel."""
        return list(self._values.values())

    def add_observations(self, values: list[_Scalar]) -> None:
        for value in values:
            self._remember(value)

    def _remember(self, value: _Scalar) -> None:
        if isinstance(value, str):
            if not value:
                return
            if len(value) > _MAX_LITERAL:
                raise EvidenceExportError("omitted text exceeds the literal limit")
        key = json.dumps(value, ensure_ascii=False)
        if key not in self._values and len(self._values) >= _MAX_VALUES:
            raise EvidenceExportError("too many distinct omitted values in evidence export")
        self._values[key] = value
        if isinstance(value, str):
            self._strings.add(value)
        elif isinstance(value, bool):
            self._booleans.add(key)
        else:
            number = _decimal(key)
            if number is None:
                raise EvidenceExportError("omitted number must be finite and at most 128 characters")
            self._numbers.add(number)

    def _section(self, key: str, parent: str) -> str | None:
        if "dialogue" in self.sections and (
            (parent == "messages" and key == "content") or (parent == "steps" and key == "message")
        ):
            return "dialogue"
        if "tool_arguments" in self.sections and key in {"tool_args", "arguments"}:
            return "tool_arguments"
        if "verdict_reasoning" in self.sections and (
            key == "reasoning" or (parent == "judge_calls" and key == "summary")
        ):
            return "verdict_reasoning"
        return None

    def observe(self, payload: object) -> None:
        """Collect every scalar leaf below a selected member or section."""
        budget = _Budget()

        def walk(value: Any, depth: int, data: bool, selected: bool, parent: str = "") -> None:
            budget.add(value, depth)
            if isinstance(value, dict):
                for key, child in value.items():
                    budget.add(key, depth)
                    payload = data or _tool_payload(parent, key)
                    omit = key in self.fields if payload else self._section(key, parent) is not None
                    walk(child, depth + 1, payload or key in _PAYLOADS, selected or omit, key)
            elif isinstance(value, (list, tuple)):
                for child in value:
                    walk(child, depth + 1, data, selected, parent)
            elif selected and isinstance(value, (str, int, float, bool)):
                self._remember(value)

        walk(payload, 0, False, False)

    def _contains_literal(self, value: str) -> bool:
        return (
            any(token in value for token in self._strings)
            or (bool(self.fields) and any(match[1] in self.fields for match in _MEMBER.finditer(value)))
            or (bool(self._numbers) and any(_decimal(match[0]) in self._numbers for match in _NUMBER.finditer(value)))
            or (bool(self._booleans) and any(match[0].lower() in self._booleans for match in _BOOLEAN.finditer(value)))
        )

    def text(self, value: str) -> str:
        # Match raw text as well as serialized strings with one or two escape layers.
        original = value
        for _ in range(2):
            if self._contains_literal(value):
                return _OMITTED
            if "\\" not in value or (decoded := _unescape(value)) == value:
                return original
            value = decoded
        return _OMITTED if self._contains_literal(value) else original

    def reasoning(self, value: str) -> str:
        return _OMITTED if value and "verdict_reasoning" in self.sections else self.text(value)

    def dialogue(self, value: str) -> str:
        return _OMITTED if value and "dialogue" in self.sections else self.text(value)

    def _identifier(self, value: str) -> str:
        if self.text(value) == value:
            return value
        if value not in self._identifiers:
            self._identifiers[value] = f"filtered-call-{uuid4().hex}"
        return self._identifiers[value]

    def project(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Produce a JSON projection without modifying the grading inputs."""
        budget = _Budget()

        def walk(value: Any, depth: int, data: bool, key: str = "") -> Any:
            budget.add(value, depth)
            if isinstance(value, dict):
                visible = {}
                for member, child in value.items():
                    budget.add(member, depth)
                    payload = data or _tool_payload(key, member)
                    if payload and (member in self.fields or self.text(member) != member):
                        continue
                    section = None if data else self._section(member, key)
                    name = self._identifier(member) if key == "tool_status" and not data else member
                    if section and child:
                        visible[name] = {} if section == "tool_arguments" else _OMITTED
                    else:
                        visible[name] = walk(child, depth + 1, payload or member in _PAYLOADS, member)
                return visible
            if isinstance(value, (list, tuple)):
                return [walk(child, depth + 1, data, key) for child in value]
            if isinstance(value, str) and (data or key not in _CONTROL):
                if key in _PROVIDER_IDS and not data:
                    return self._identifier(value)
                return self.text(value)
            if data and isinstance(value, (int, float)):
                token = json.dumps(value)
                if token in self._booleans if isinstance(value, bool) else _decimal(token) in self._numbers:
                    return None
            return value

        return walk(payload, 0, False)
