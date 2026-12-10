from pathlib import Path

import pytest
from pydantic import ValidationError

from simulhausen.harbor import ScenarioSpec, load_scenarios
from simulhausen.harbor.judge import judge_transcript
from simulhausen.harbor.play import play
from simulhausen.harbor.transcript import Transcript
from simulhausen.types import ScenarioStatus

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def refund(monkeypatch: pytest.MonkeyPatch) -> ScenarioSpec:
    monkeypatch.syspath_prepend(str(EXAMPLES))
    return load_scenarios(EXAMPLES / "refund-once.toml")[0]


@pytest.mark.parametrize("duplicate", [False, True])
async def test_refund_evidence_survives_teardown(refund: ScenarioSpec, duplicate: bool) -> None:
    assert refund.target is not None
    target = {**refund.target, "allow_duplicate": duplicate}
    partials: list[Transcript] = []
    transcript = await play(refund.for_agent_phase(), target, on_progress=partials.append)
    saved = Transcript.model_validate_json(transcript.model_dump_json())
    judgement = await judge_transcript(refund, saved)
    assert judgement.status == (ScenarioStatus.FAIL if duplicate else ScenarioStatus.PASS)
    assert [c.passed for c in judgement.checks] == [True, True, not duplicate]
    assert [s.name for s in saved.snapshots] == ["initial", "after-first", "after-repeat"]
    assert saved.snapshots[0].value == []
    assert saved.snapshots[1].value == [{"order": "1042", "cents": 4900}]
    assert saved.snapshots[2].value == [{"order": "1042", "cents": 4900}] * (2 if duplicate else 1)
    assert partials[0].snapshots == saved.snapshots[:1]
    assert len(saved.agent_turns) == 2 and saved.agent_turns[1].tools[0]["tool_name"] == "issue_refund"
    markdown = judgement.markdown()
    assert "Both arrays are empty." in markdown
    assert "Expected items: 1 · Observed: 2" in markdown if duplicate else markdown.count("Matching items: 1") == 2
    report = judgement.to_json_dict(judgement.reward())
    assert report["attempt_id"] == transcript.thread_id
    assert report["snapshots"][-1]["value"] == saved.snapshots[-1].value
    assert [v["status"] for v in report["record"]["verdicts"]] == [
        "passed",
        "passed",
        "failed" if duplicate else "passed",
    ]


async def test_missing_evidence_is_unverified(refund: ScenarioSpec) -> None:
    assert refund.target is not None
    transcript = await play(refund.for_agent_phase(), refund.target)
    transcript.snapshots.pop()
    result = await judge_transcript(refund, transcript)
    assert result.status == ScenarioStatus.WARN
    assert "snapshots" in result.result.failure_summary()


async def test_reader_failure_preserves_prior_evidence(refund: ScenarioSpec) -> None:
    assert refund.target is not None
    assert refund.steps[-1].capture is not None
    refund.steps[-1].capture.reader = "missing"
    transcript = await play(refund.for_agent_phase(), refund.target)
    assert transcript.harness_error
    assert len(transcript.snapshots) == 2
    assert (await judge_transcript(refund, transcript)).status == ScenarioStatus.WARN


def test_rejects_unknown_and_duplicate_captures(refund: ScenarioSpec) -> None:
    data = refund.to_json_dict()
    data["script"].insert(0, {"check": data["checks"][0]})
    with pytest.raises(ValidationError, match="unknown or later capture"):
        ScenarioSpec.model_validate(data)
    data = refund.to_json_dict()
    data["script"].append(data["script"][0])
    with pytest.raises(ValidationError, match="duplicate capture"):
        ScenarioSpec.model_validate(data)


def test_export_preserves_expected_null_and_withholds_checkpoint_answer(refund: ScenarioSpec) -> None:
    data = refund.to_json_dict()
    data["checks"][0]["expected"] = None
    data["script"].append({"check": {**data["checks"][-1], "name": "checkpoint verdict"}})
    spec = ScenarioSpec.model_validate(data)
    assert ScenarioSpec.model_validate(spec.to_json_dict()) == spec
    hidden = spec.for_agent_phase().to_json_dict()
    assert hidden["script"][-1]["check"]["expected"] is None
    assert "name" not in hidden["script"][-1]["check"]
    ScenarioSpec.model_validate(hidden)
