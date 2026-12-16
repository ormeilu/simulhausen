"""Count the full UTF-8 bytes of complete CI comment fragments."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from simulhausen._report_locale import ReportMessages

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

DEFAULT_COMMENT_MAX_BYTES = 60_000
_GITLAB_COMMENT_MAX_BYTES = 900_000
MIN_COMMENT_MAX_BYTES = 256
MAX_COMMENT_CASES = 5


def default_comment_max_bytes() -> int:
    return _GITLAB_COMMENT_MAX_BYTES if os.environ.get("GITLAB_CI") == "true" else DEFAULT_COMMENT_MAX_BYTES


def comment_max_bytes(value: int | str | None = None, *, locale: str = "en") -> int:
    if value is None:
        return default_comment_max_bytes()
    msg = ReportMessages(locale)
    message = msg("comment byte limit must be an integer of at least {minimum}", minimum=MIN_COMMENT_MAX_BYTES)
    try:
        limit = int(value) if isinstance(value, str) else value
    except ValueError as exc:
        raise ValueError(message) from exc
    if not isinstance(limit, int) or limit < MIN_COMMENT_MAX_BYTES:
        raise ValueError(message)
    return limit


class CommentBudget:
    def __init__(self, max_bytes: int | None, *, locale: str) -> None:
        self._remaining = comment_max_bytes(max_bytes, locale=locale)

    def take(self, *variants: str) -> str:
        """Use the first complete variant that fits and count its bytes once."""
        for variant in variants:
            size = len(variant.encode("utf-8"))
            if size <= self._remaining:
                self._remaining -= size
                return variant
        return ""

    def take_cases(self, rows: Iterable[tuple[str, ...]], *, total: int, omitted: Callable[[int], str]) -> str:
        """Use as many complete rows as fit, reserving room for the omitted case count."""
        if not total:
            return ""

        kept: list[str] = []
        choices: list[tuple[str, ...]] = []

        def block(lines: list[str]) -> str:
            remaining = total - len(lines)
            tail = ["- " + omitted(remaining)] if remaining else []
            return "\n" + "\n".join([*lines, *tail]) + "\n"

        # Try all rows first, including those beyond the digest's five-case preview.
        complete = []
        size = 1
        for variants in rows:
            size += len(variants[0].encode("utf-8")) + 1
            if len(choices) < MAX_COMMENT_CASES:
                choices.append(variants)
            if size > self._remaining and len(choices) >= min(total, MAX_COMMENT_CASES):
                break
            complete.append(variants[0])
        if len(complete) == total:
            return self.take(block(complete))

        # A long answer for the first case must not crowd out the next four diagnoses.
        candidates, choices = choices, []
        for variants in candidates:
            shortest = min(variants, key=lambda row: len(row.encode("utf-8")))
            if len(block([*kept, shortest]).encode("utf-8")) <= self._remaining:
                kept.append(shortest)
                choices.append(variants)
        for index, variants in enumerate(choices):
            for row in variants:
                kept[index] = row
                if len(block(kept).encode("utf-8")) <= self._remaining:
                    break
        return self.take(block(kept))
