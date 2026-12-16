"""Render a single question and its response without guessing which turn failed."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from html import escape
from typing import TYPE_CHECKING

from simulhausen.types import ScenarioStatus

if TYPE_CHECKING:
    from simulhausen._report_locale import ReportMessages
    from simulhausen.diff import ScenarioDelta
    from simulhausen.evidence_export import _Redactor
    from simulhausen.types import AnswerReference, ScenarioResult


@dataclass(frozen=True)
class Exchange:
    question: str
    answer: str


def read_exchange(messages: object) -> Exchange | None:
    """Only pair a complete, unambiguous single turn, including in older JSON reports."""
    match messages:
        case [
            {"role": "user", "content": str(question)} as user,
            {"role": "assistant", "content": str(answer)} as assistant,
        ]:
            if any(m.get("kind") == "event" for m in (user, assistant)):
                return None
            if question.strip() and "[omitted]" not in (question, answer):
                return Exchange(question, answer)
    return None


def exchange(result: ScenarioResult) -> Exchange | None:
    return read_exchange(result.messages)


def _literal(value: str) -> str:
    """Keep Markdown, table delimiters and mentions inert even inside a disclosure."""
    # Escape after projection, before adding the renderer's own line breaks.
    text = escape(value.encode("utf-8", errors="replace").decode(), quote=False)
    return re.sub(r"\r\n?|\n", "<br>", text.translate(_PUNCTUATION))


_PUNCTUATION = str.maketrans({ch: f"&#{ord(ch)};" for ch in "\\`*_[]!#~@|/"})


def _highlight_changes(before: str, after: str) -> tuple[str, str]:
    """Emphasize local edits in similar replies without decorating entire paraphrases."""
    if max(len(before), len(after)) > 1500 or not after.strip():
        return _literal(before), _literal(after)
    left, right = (re.findall(r"\w+|\s+|[^\w\s]", s) for s in (before, after))
    edits = SequenceMatcher(None, left, right, autojunk=False)
    if edits.ratio() < 0.65:
        return _literal(before), _literal(after)

    def token_group(words: list[str], changed: bool) -> str:
        text = _literal("".join(words))
        return f"<strong>{text}</strong>" if changed and text.strip() else text

    old, new = [], []
    for tag, a, b, c, d in edits.get_opcodes():
        old.append(token_group(left[a:b], tag != "equal"))
        new.append(token_group(right[c:d], tag != "equal"))
    return "".join(old), "".join(new)


def exchange_lines(pair: Exchange, msg: ReportMessages, delta: ScenarioDelta | None) -> list[str]:
    """Show an actual passing answer for this exact question, never a synthetic reference."""
    lines = [f"> **{msg('Question')}** · {_literal(pair.question)}", ""]
    current = pair.answer if pair.answer.strip() else msg("Empty reply")
    if delta and delta.base and "changed" not in delta.basis.values():
        previous = delta.base.passing_answers.get(pair.question)
        if previous:
            left, right = _highlight_changes(previous, current)
            lines += [
                f"| {msg('Baseline answer (PASS)')} | {msg('Current answer (FAIL)')} |",
                "|---|---|",
                f"| {left} | {right} |",
                "",
            ]
            return lines
    return [*lines, f"**{msg('Agent reply')}**", "", _literal(current), ""]


def answer_card(
    result: ScenarioResult,
    msg: ReportMessages,
    *,
    delta: ScenarioDelta | None = None,
    redactor: _Redactor | None = None,
) -> list[str]:
    """Pair a failed reply with the recorded verdict and optional author-supplied reference."""
    if result.status is not ScenarioStatus.FAIL or result._snapshot_report or redactor is not None:
        return []
    pair = exchange(result)
    if pair is None:
        return []
    lines = exchange_lines(pair, msg, delta)
    failed = [v for v in result.verdicts if v.failed]
    for verdict in failed:
        lines += [f"- ❌ **{_literal(verdict.criterion)}**"]
        if verdict.reasoning:
            lines.append(f"  — {_literal(verdict.reasoning)}")
    if failed:
        lines.append("")
    elif result.judge_score and not result.judge_score.passed:
        score = result.judge_score
        lines += [msg("{score}/10 (threshold {threshold})", score=score.raw_score, threshold=score.threshold), ""]
        if score.reasoning:
            lines += [_literal(score.reasoning), ""]
    elif result.reasoning:
        lines += [_literal(result.reasoning), ""]

    if reference := result.answer_reference:
        lines += reference_lines(reference, msg)
    return lines


def reference_lines(reference: AnswerReference, msg: ReportMessages) -> list[str]:
    lines = [f"<details><summary>{msg('Reference answer')}</summary>", "", _literal(reference.answer), ""]
    if reference.source:
        lines += [f"**{msg('Source')}** · {_literal(reference.source)}", ""]
    return [*lines, "</details>", ""]


def review_explanation(result: ScenarioResult, msg: ReportMessages) -> tuple[str, list[str]]:
    """Lead with the most specific explanation and keep each verdict once."""
    failed = [v for v in result.verdicts if v.failed]
    checks = []
    if failed:
        reason = failed[0].reasoning or failed[0].criterion
        if failed[0].reasoning:
            checks.append(msg("failed criterion: {criterion}", criterion=_literal(failed[0].criterion)))
        checks.extend(f"**{_literal(v.criterion)}** — {_literal(v.reasoning)}" for v in failed[1:])
    elif (score := result.judge_score) and not score.passed:
        reason = score.reasoning or ""
        checks.append(msg("{score}/10 (threshold {threshold})", score=score.raw_score, threshold=score.threshold))
    else:
        reason = result.reasoning or ""
    if len(reason) > 220:
        checks.append(_literal(reason))
        reason = reason[:219] + "…"
    return _literal(reason), checks
