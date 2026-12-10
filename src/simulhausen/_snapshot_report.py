"""Presentation shared by the detailed pytest and Harbor reports."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from html import escape
from itertools import islice
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pydantic import JsonValue

    from simulhausen._report_locale import ReportMessages
    from simulhausen.evidence_export import _Redactor
    from simulhausen.types import CriterionStatus, ScenarioResult, SnapshotReportText, _SnapshotCheck


def failure_summary(result: ScenarioResult) -> str:
    """Keep the snapshot mismatch in its dedicated check row."""
    if (report := result._snapshot_report) is None:
        return result.failure_summary()
    excluded = {check.number for check in report.checks}
    other_verdicts = [
        verdict for index, verdict in enumerate(result.verdicts, 1) if index - report.criterion_count not in excluded
    ]
    if report.failure_reason or result.reasoning or result.judge_score or any(not v.passed for v in other_verdicts):
        return result._format_failure_summary(report.failure_reason, other_verdicts)
    return ""


def snapshot_title(
    check: _SnapshotCheck, msg: ReportMessages, *, markdown: bool = False, redact: Callable[[str], str] = str
) -> str:
    label = redact(check.snapshot)
    if markdown:
        label = _code(label)
    if check.name is None:
        return msg("Snapshot {snapshot}", snapshot=label)
    name = redact(check.name)
    if markdown:
        name = _markdown_literal(name)
    return msg("{name} (snapshot {snapshot})", name=name, snapshot=label)


def snapshot_diagnosis(check: _SnapshotCheck, msg: ReportMessages) -> str | None:
    """Return the authored diagnosis for one inserted copy of an expected item."""
    if check.report is None or check.capture_step is None:
        return None
    diagnosis = _localized(check.report.duplicate, msg)
    expected, observed = check.expected, check.observed
    if not diagnosis or not isinstance(expected, list) or not isinstance(observed, list):
        return None
    if not expected or len(observed) != len(expected) + 1:
        return None
    before, after = [_json(item) for item in expected], [_json(item) for item in observed]
    inserted = next((index for index, value in enumerate(before) if value != after[index]), len(before))
    if after[inserted] in before and before[inserted:] == after[inserted + 1 :]:
        return diagnosis
    return None


def snapshot_stage(check: _SnapshotCheck, status: CriterionStatus, msg: ReportMessages) -> str | None:
    """Describe an annotated stage with recorded evidence as a Markdown line."""
    if check.report is None or status == "inconclusive":
        return None
    stage = _localized(check.report.stage, msg)
    if status == "passed":
        authored = _localized(check.report.matched, msg)
        fallback = msg("Matches the expected state.")
    else:
        diagnosis = snapshot_diagnosis(check, msg)
        authored = (_localized(check.report.duplicate_observation, msg) or diagnosis) if diagnosis else None
        fallback = msg("Snapshot values differ.")
    if not stage and not authored:
        return None
    label = _markdown_literal(stage) if stage else msg("Snapshot {snapshot}", snapshot=_code(check.snapshot))
    return f"{label} — {_markdown_literal(authored or fallback)}"


def snapshot_timeline(
    stages: list[tuple[int, str]], details: list[str], msg: ReportMessages, *, heading: str
) -> list[str]:
    if not stages:
        return []
    return [
        "",
        heading,
        "",
        *(line for _, line in sorted(stages, key=lambda stage: stage[0])),
        "",
        f"<details><summary>{msg('Snapshot check details')}</summary>",
        "",
        *details,
        "",
        "</details>",
        "",
    ]


def _localized(value: SnapshotReportText | None, msg: ReportMessages) -> str | None:
    if isinstance(value, dict):
        return next((text for locale, text in value.items() if locale == msg.locale), None)
    return value


def _markdown_literal(value: str) -> str:
    return re.sub(r"([\\`*_\[\]~])", r"\\\1", escape(" ".join(value.splitlines()), quote=False))


def snapshot_details(
    check: _SnapshotCheck,
    passed: bool,
    msg: ReportMessages,
    *,
    markdown: bool = False,
    redactor: _Redactor | None = None,
) -> list[str]:
    """Render projected values first, then describe changes only if their full inputs are visible."""
    expected, observed = check.expected, check.observed
    changed_by_policy = False
    if redactor is not None:
        projected = redactor.project({"expected": expected, "observed": observed})
        changed_by_policy = _json(expected) != _json(projected["expected"]) or _json(observed) != _json(
            projected["observed"]
        )
        expected, observed = projected["expected"], projected["observed"]
    value_format = _code if markdown else str
    prefix = "  - " if markdown else ""
    lines: list[str] = []
    if passed:
        if isinstance(expected, list):
            summary = msg("Matching items: {count}", count=len(expected)) if expected else msg("Both arrays are empty.")
        elif isinstance(expected, dict):
            summary = (
                msg("Matching fields: {count}", count=len(expected)) if expected else msg("Both objects are empty.")
            )
        else:
            summary = msg("Expected and observed: {value}", value=value_format(_preview(expected)))
        return [prefix + summary]
    if isinstance(expected, list) and isinstance(observed, list):
        lines.append(
            prefix
            + msg("Expected items: {expected} · Observed: {observed}", expected=len(expected), observed=len(observed))
        )
    if changed_by_policy:
        return [*lines, prefix + msg("Some snapshot evidence was omitted. The original differences are unavailable.")]
    if not isinstance(expected, (dict, list)) and not isinstance(observed, (dict, list)):
        return [
            prefix
            + msg(
                "Expected {expected}, observed {observed}.",
                expected=value_format(_preview(expected)),
                observed=value_format(_preview(observed)),
            )
        ]
    if redactor is not None and "verdict_reasoning" in redactor.sections:
        return lines or [prefix + msg("Snapshot values differ.")]

    for index, change in enumerate(islice(_differences(expected, observed, "$"), 9)):
        if index == 8:
            lines.append(prefix + msg("The full snapshot evidence contains additional differences."))
            break
        lines.append(
            prefix
            + msg(
                change.message,
                path=value_format(change.path),
                expected=value_format(_preview(change.expected)),
                observed=value_format(_preview(change.observed)),
            )
        )
    return lines


def _code(value: str) -> str:
    value = value.replace("\r", r"\r").replace("\n", r"\n")
    fence = "`" * (1 + max((len(run) for run in re.findall(r"`+", value)), default=0))
    return f"{fence} {value} {fence}" if "`" in value or value != value.strip() else f"{fence}{value}{fence}"


def _json(value: JsonValue) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _preview(value: JsonValue) -> str:
    if isinstance(value, dict) and value and all(not isinstance(field, (dict, list)) for field in value.values()):
        preview = ", ".join(f"{key}={_json(field)}" for key, field in sorted(value.items()))
    else:
        preview = _json(value)
    return preview if len(preview) <= 144 else preview[:143] + "…"


@dataclass(frozen=True)
class _Difference:
    message: str
    path: str
    expected: JsonValue = None
    observed: JsonValue = None


def _differences(expected: JsonValue, observed: JsonValue, path: str) -> Iterator[_Difference]:
    # Keep the presentation's equality semantics identical to the check's JSON comparison.
    if _json(expected) == _json(observed):
        return
    if isinstance(expected, dict) and isinstance(observed, dict):
        for key in sorted(expected.keys() | observed.keys()):
            field = f"{path}.{key}" if key.isidentifier() else f"{path}[{_json(key)}]"
            if key not in expected:
                yield _Difference("Unexpected field {path} = {observed}.", field, observed=observed[key])
            elif key not in observed:
                yield _Difference("Missing field {path} = {expected}.", field, expected=expected[key])
            else:
                yield from _differences(expected[key], observed[key], field)
    elif isinstance(expected, list) and isinstance(observed, list):
        yield from _array_differences(expected, observed, path)
    else:
        yield _Difference("At {path}, expected {expected}, observed {observed}.", path, expected, observed)


def _array_differences(expected: list[JsonValue], observed: list[JsonValue], path: str) -> Iterator[_Difference]:
    before, after = [_json(item) for item in expected], [_json(item) for item in observed]
    counts_before, counts_after = Counter(before), Counter(after)
    if counts_before == counts_after:
        index = next(index for index, (left, right) in enumerate(zip(before, after, strict=True)) if left != right)
        yield _Difference(
            "Item order differs at {path}. Expected {expected}, observed {observed}.",
            f"{path}[{index}]",
            expected[index],
            observed[index],
        )
        return

    removed, added = counts_before - counts_after, counts_after - counts_before
    if not removed:
        order_changed = not _is_subsequence(before, after)
    elif not added:
        order_changed = not _is_subsequence(after, before)
    else:
        shared_unique = {token for token, count in counts_before.items() if count == counts_after[token] == 1}
        order_changed = [token for token in before if token in shared_unique] != [
            token for token in after if token in shared_unique
        ]
    if order_changed:
        yield _Difference("Shared items are in a different order at {path}.", path)

    # Align small mixed edits so one insertion does not shift every later row.
    # For larger collections, avoid SequenceMatcher's quadratic worst case.
    if removed and added and not order_changed and max(len(before), len(after)) <= 256:
        for operation, first, last, actual_first, actual_last in SequenceMatcher(
            None, before, after, autojunk=False
        ).get_opcodes():
            if operation == "equal":
                continue
            pairs = min(last - first, actual_last - actual_first)
            for offset in range(pairs):
                yield from _differences(
                    expected[first + offset], observed[actual_first + offset], f"{path}[{actual_first + offset}]"
                )
            for index in range(first + pairs, last):
                yield _Difference("Missing item at {path}: {expected}.", f"{path}[{index}]", expected=expected[index])
            for index in range(actual_first + pairs, actual_last):
                duplicate = 0 < counts_before[after[index]] < counts_after[after[index]]
                yield _extra_item(path, index, observed[index], duplicate)
        return

    missing, extra = counts_after.copy(), counts_before.copy()
    for index, token in enumerate(before):
        missing[token] -= 1
        if missing[token] < 0:
            yield _Difference("Missing item at {path}: {expected}.", f"{path}[{index}]", expected=expected[index])
    for index, token in enumerate(after):
        extra[token] -= 1
        if extra[token] < 0:
            yield _extra_item(path, index, observed[index], token in counts_before)


def _extra_item(path: str, index: int, value: JsonValue, duplicate: bool) -> _Difference:
    message = "Extra duplicate item at {path}: {observed}." if duplicate else "Extra item at {path}: {observed}."
    return _Difference(message, f"{path}[{index}]", observed=value)


def _is_subsequence(shorter: list[str], longer: list[str]) -> bool:
    remaining = iter(longer)
    return all(token in remaining for token in shorter)
