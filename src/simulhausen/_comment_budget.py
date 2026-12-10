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

        def block(lines: list[str]) -> str:
            remaining = total - len(lines)
            tail = ["- " + omitted(remaining)] if remaining else []
            return "\n" + "\n".join([*lines, *tail]) + "\n"

        for variants in rows:
            for row in variants:
                if len(block([*kept, row]).encode("utf-8")) <= self._remaining:
                    kept.append(row)
                    break
        return self.take(block(kept))
