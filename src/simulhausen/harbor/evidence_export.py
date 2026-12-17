"""Write a shareable bundle from a completed SDK attempt."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any, TypedDict

from simulhausen._report_locale import ReportMessages
from simulhausen.harbor.judge import CheckOutcome, GradedCriterion, _judgement_markdown
from simulhausen.harbor.paths import (
    RESULT_FILE,
    REWARD_FILE,
    TRAJECTORY_FILE,
    TRANSCRIPT_FILE,
    TRANSCRIPT_MARKDOWN_FILE,
)
from simulhausen.harbor.transcript import (
    FILTERED_TRANSCRIPT_FORMAT,
    Transcript,
    _trajectory,
    _transcript_markdown,
    write_json,
    write_text,
)
from simulhausen.reporting import deserialize_records
from simulhausen.types import CriterionVerdict

if TYPE_CHECKING:
    from simulhausen.evidence_export import EvidenceExportPolicy, _Redactor
    from simulhausen.harbor.judge import Judgement

__all__ = ["export_attempt"]


class _AttemptInput(TypedDict):
    transcript: dict[str, Any] | None
    result: dict[str, Any]
    events: dict[str, list[dict[str, Any]]]
    snapshot_report: dict[str, Any] | None


def export_attempt(out_dir: Path, judgement: Judgement, *, policy: EvidenceExportPolicy, locale: str = "en") -> None:
    """Write a filtered attempt to a new directory. The supplied judgement stays intact."""
    redactor = policy._redactor()
    captured = _capture_attempt(judgement, {})
    _observe_attempt(redactor, captured)
    _publish_attempt(out_dir, captured, redactor, locale=locale)


def _capture_attempt(judgement: Judgement, events: dict[str, list[dict[str, Any]]]) -> _AttemptInput:
    snapshot_report = judgement.result._snapshot_report
    return {
        "transcript": judgement.transcript.model_dump(mode="json") if judgement.transcript is not None else None,
        "result": judgement.to_json_dict(judgement.reward()),
        "events": events,
        "snapshot_report": snapshot_report.model_dump(mode="json") if snapshot_report is not None else None,
    }


def _observe_attempt(redactor: _Redactor, captured: _AttemptInput) -> None:
    redactor.observe(captured["transcript"])
    redactor.observe(captured["result"])
    if captured["snapshot_report"] is not None:
        redactor.observe(captured["snapshot_report"])
    for events in captured["events"].values():
        redactor.observe(events)


def _render_attempt_markdown(
    redactor: _Redactor,
    visible: dict[str, Any],
    result: dict[str, Any],
    snapshot_report: dict[str, Any] | None,
    msg: ReportMessages,
) -> str:
    record = deserialize_records([result["record"] | {"_snapshot_report": snapshot_report}])[0]
    criteria = [
        GradedCriterion(row["number"], CriterionVerdict.model_validate(row), row["step"]) for row in result["verdicts"]
    ]
    checks = [CheckOutcome(**row) for row in result["checks"]]
    outcome = _judgement_markdown(
        record.result,
        criteria,
        checks,
        msg,
        redact=redactor.text,
        redact_reasoning=redactor.reasoning,
        redactor=redactor,
    )
    return _transcript_markdown(Transcript.model_validate(visible), outcome, msg)


def _publish_attempt(out_dir: Path, captured: _AttemptInput, redactor: _Redactor, *, locale: str) -> None:
    msg = ReportMessages(locale)
    transcript = captured["transcript"]
    result = captured["result"]
    payloads = {RESULT_FILE: redactor.project(result)}
    if (reward := result["reward"]) is not None:
        payloads[REWARD_FILE] = redactor.project(reward)
    texts = {
        f"events/{stream_id}.jsonl": "".join(json.dumps(redactor.project(event)) + "\n" for event in events)
        for stream_id, events in captured["events"].items()
    }
    if transcript is not None:
        visible = redactor.project(transcript)
        if visible != transcript:
            visible["format"] = FILTERED_TRANSCRIPT_FORMAT
        payloads[TRANSCRIPT_FILE] = visible
        payloads[TRAJECTORY_FILE] = _trajectory(Transcript.model_validate(transcript), project=redactor.project)
        texts[TRANSCRIPT_MARKDOWN_FILE] = _render_attempt_markdown(
            redactor, visible, result, captured["snapshot_report"], msg
        )
    # A fresh directory can never retain an older raw report or backup.
    if out_dir.exists() or out_dir.is_symlink():
        raise FileExistsError(out_dir)
    out_dir.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out_dir.parent, prefix=".attempt-") as directory:
        staged = Path(directory)
        for name, payload in payloads.items():
            write_json(staged / name, payload)
        for name, content in texts.items():
            path = staged / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_text(path, content)
        staged.rename(out_dir)
