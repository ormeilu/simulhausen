from dataclasses import replace

import pytest

from simulhausen._provenance import declaration_provenance, observed_provenance
from simulhausen.harbor.judge import CheckOutcome, Judgement
from simulhausen.harbor.registered_checks import RegisteredCheckProvider
from simulhausen.harbor.spec import ScenarioSpec
from simulhausen.harbor.transcript import ScenarioRef, Transcript, WorldSnapshot
from simulhausen.types import ScenarioResult


@pytest.mark.parametrize(("backend", "vendor"), [("http-openai", "OPENAI"), ("http-anthropic", "ANTHROPIC")])
def test_provider_endpoint_changes_comparison_but_credentials_do_not(
    monkeypatch: pytest.MonkeyPatch, backend: str, vendor: str
) -> None:
    spec = ScenarioSpec(name="Refund", description="Test", criteria=["Check"])
    monkeypatch.setenv("SIMULHAUSEN_MODEL", f"{backend}:local")
    monkeypatch.setenv(f"{vendor}_BASE_URL", "https://test.invalid/a")
    before = declaration_provenance(spec)
    monkeypatch.setenv(f"{vendor}_API_KEY", "rotated")
    assert declaration_provenance(spec) == before
    monkeypatch.setenv(f"{vendor}_BASE_URL", "https://test.invalid/b")
    after = declaration_provenance(spec)
    assert {key for key, value in before.items() if after[key] != value} == {"scenario", "judge"}


def test_effective_judge_model_and_rubric_get_independent_fingerprints(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = ScenarioSpec(
        name="Refund", description="Check the refund", criteria=["Ask for the order"], judge_model="openai:original"
    )
    monkeypatch.delenv("SIMULHAUSEN_MODEL", raising=False)
    monkeypatch.delenv("SIMULHAUSEN_JUDGE_MODEL", raising=False)
    original = declaration_provenance(spec)
    monkeypatch.setenv("SIMULHAUSEN_JUDGE_MODEL", "openai:replacement")
    judge_changed = declaration_provenance(spec)
    criteria_changed = declaration_provenance(spec.model_copy(update={"criteria": ["Ask for the invoice"]}))

    assert {key for key, value in original.items() if judge_changed[key] != value} == {"judge"}
    assert {key for key, value in judge_changed.items() if criteria_changed[key] != value} == {"criteria"}


def test_callback_version_and_actual_initial_inputs_get_distinct_fingerprints() -> None:
    spec = ScenarioSpec.model_validate(
        {
            "id": "refund",
            "name": "Refund",
            "description": "Check the refund",
            "script": [
                {"capture": {"name": "first", "reader": "ledger"}},
                {"agent": True},
                {"capture": {"name": "last", "reader": "ledger"}},
            ],
            "checks": [{"type": "registered", "check": "ledger", "snapshot": "last"}],
            "world": {"generate": {"order": {"name": "order"}}},
        }
    )
    check = CheckOutcome(1, "registered", "ledger", True, provider=RegisteredCheckProvider("shop", "1.0", "shop:check"))
    transcript = Transcript(
        simulhausen_version="test",
        scenario=ScenarioRef(id=spec.id, name=spec.name, description=spec.description),
        thread_id="refund-1",
        stop_reason="script_end",
        world_seed=42,
        generated_inputs={"order": "initial-order"},
        snapshots=[
            WorldSnapshot(name="first", reader="ledger", step=0, value=[]),
            WorldSnapshot(name="last", reader="ledger", step=2, value=["refund"]),
        ],
    )
    result = ScenarioResult(name=spec.name, description=spec.description, success=True)
    judgement = Judgement(spec, result, checks=[check], transcript=transcript)
    original = observed_provenance(judgement)

    new_check = replace(check, provider=RegisteredCheckProvider("shop", "1.1", "shop:check"))
    changed = observed_provenance(replace(judgement, checks=[new_check]))
    assert {key for key in original if changed[key] != original[key]} == {"criteria_versions"}
    assert observed_provenance(replace(judgement, checks=[replace(check, provider=None)])) == {
        "inputs": original["inputs"]
    }

    def with_transcript(**updates: object) -> dict[str, str]:
        return observed_provenance(replace(judgement, transcript=transcript.model_copy(update=updates)))

    assert with_transcript(generated_inputs={"order": "new-order"})["inputs"] != original["inputs"]
    later_capture = transcript.snapshots[1].model_copy(update={"value": ["refund", "duplicate"]})
    assert with_transcript(snapshots=[transcript.snapshots[0], later_capture]) == original
    assert "inputs" not in with_transcript(snapshots=[later_capture])
