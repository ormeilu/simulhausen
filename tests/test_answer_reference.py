import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from agno.models.base import Model
from harbor_support import TARGET, ScriptedJudge, support_agent, write_scenarios
from pydantic import ValidationError

import simulhausen as sim
from simulhausen._provenance import declaration_provenance
from simulhausen.harbor import load_scenarios
from simulhausen.harbor.judge import judge_transcript
from simulhausen.harbor.play import play
from simulhausen.reporting import deserialize_records, serialize_records, to_json

REFERENCE = sim.AnswerReference(answer="Returns take 14 days.", source="FAQ-123")


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"answer": ""},
        {"answer": "  "},
        {"answer": 123},
        {"answer": "Yes", "source": ""},
        {"answer": "Yes", "source": "  "},
        {"answer": "Yes", "extra": True},
    ],
)
def test_invalid_reference(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        sim.AnswerReference.model_validate(fields)


def assert_private(text: str) -> None:
    assert "answer_reference" not in text
    assert REFERENCE.answer not in text
    assert "FAQ-123" not in text


def assert_cache_private(cache_dir: Path) -> None:
    entries = list(cache_dir.glob("*.pkl"))
    assert entries
    for entry in entries:
        assert_private(str(entry.read_bytes()))


async def test_reference_stays_out_of_prompts_cache_and_evidence(
    monkeypatch: pytest.MonkeyPatch, cache_dir: Path
) -> None:
    verdict = sim.CriterionVerdict(criterion="Answers", reasoning="Responded", status="passed")
    backend = Mock()
    backend.return_value.arun = AsyncMock(
        side_effect=[
            SimpleNamespace(content=sim.UserTurn(message="How long?", goal_achieved=False)),
            SimpleNamespace(content=sim.JudgeVerdict(verdicts=[verdict], summary="OK")),
        ]
    )
    monkeypatch.setattr("simulhausen.agents.Agent", backend)
    sim.configure(model=cast(Model, SimpleNamespace(id="offline")), cache_key="faq")
    for reference in (REFERENCE, None):
        result = await sim.run(
            "Returns",
            "Ask about returns.",
            [support_agent(), sim.UserSimulatorAgent(), sim.JudgeAgent(["Answers"])],
            [sim.user(), sim.agent()],
            answer_reference=reference,
        )
        assert result.success
        assert result.answer_reference == reference
        assert result == replace(result, answer_reference=None)
        assert_private(repr(result))

    assert backend.return_value.arun.await_count == 2  # Both helpers replayed on the second run.
    assert_private(str(backend.mock_calls))
    assert_cache_private(cache_dir)
    assert_private(to_json(sim.collector.records, evidence=True))


async def test_all_trials_keep_the_reference_across_the_worker_hop() -> None:
    reference = sim.AnswerReference(answer="  Keep this formatting.\n")
    assert reference.source is None and reference.answer == "  Keep this formatting.\n"
    trials = await sim.run_trials(
        "Returns",
        "Ask about returns.",
        lambda: [support_agent(fail_on="broken")],
        [sim.user("broken"), sim.agent()],
        trials=2,
        concurrency=2,
        answer_reference=reference,
    )
    assert trials.failed == 2
    assert [result.answer_reference for result in trials.results] == [reference, reference]
    payload = serialize_records(sim.collector.records, _snapshot_details=True)
    restored = deserialize_records(json.loads(json.dumps(payload)))
    assert [record.result.answer_reference for record in restored] == [reference, reference]
    public = serialize_records(restored)
    assert "answer_reference" not in json.dumps(public)
    assert reference.answer.strip() not in to_json(restored)
    assert all(record.result.answer_reference is None for record in deserialize_records(public))


async def test_declarative_reference_is_only_for_reporting(tmp_path: Path) -> None:
    path = tmp_path / "returns.toml"
    path.write_text(
        """
        name = "Returns"
        description = "Ask about returns."
        criteria = ["Answers"]
        additional_context = "Order 1042"
        script = [{user = "How long?"}, {agent = true}]
        [answer_reference]
        answer = "Returns take 14 days."
        source = "FAQ-123"
        """
    )
    [spec] = load_scenarios(path)
    assert spec.answer_reference == REFERENCE
    [verifier] = load_scenarios(write_scenarios(tmp_path / "returns.json", spec.to_json_dict()))
    assert verifier == spec
    assert declaration_provenance(spec) == declaration_provenance(spec.model_copy(update={"answer_reference": None}))
    agent_spec = spec.for_agent_phase()
    assert_private(json.dumps(agent_spec.to_json_dict()))
    transcript = await play(agent_spec, TARGET)
    assert_private(transcript.model_dump_json())
    judge = ScriptedJudge(verifier.criteria)
    judgement = await judge_transcript(verifier, transcript, judge=judge)
    assert judge.calls == [(["Answers"], 2, "Order 1042")]
    assert judgement.status is sim.ScenarioStatus.PASS
    assert judgement.result.answer_reference == REFERENCE
    assert_private(json.dumps(judgement.to_json_dict(judgement.reward())))
    assert_private(to_json(sim.collector.records))
