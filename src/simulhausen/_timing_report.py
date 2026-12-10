"""Presentation of the measured dispatch-to-reply intervals for one attempt."""

from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from simulhausen._report_locale import ReportMessages
    from simulhausen.types import TargetCallTiming


def target_timing_lines(
    calls: Sequence[TargetCallTiming],
    msg: ReportMessages,
    *,
    redact: Callable[[str], str] = str,
    replayed: bool = False,
) -> list[str]:
    if not calls:
        return []
    lines = ["", f"**{msg('Target response times')}:**", ""]
    if replayed:
        lines += [msg("Response times come from the original recording."), ""]
    for index, call in enumerate(calls, 1):
        participant = "<code>" + escape(" ".join(redact(call.participant).splitlines())) + "</code>"
        fields = {"index": index, "participant": participant, "ms": call.elapsed_ns / 1_000_000}
        if call.outcome == "reply":
            line = msg("Request {index} · {participant} · full reply in {ms:.3f} ms", **fields)
        else:
            line = msg("Request {index} · {participant} · ended without a reply after {ms:.3f} ms", **fields)
        lines.append("- " + line)
    return lines
