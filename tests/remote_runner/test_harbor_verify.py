from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from pydantic import JsonValue

import simulhausen as sim
from simulhausen.harbor import play
from simulhausen.remote_runner import harbor_verify
from simulhausen.world import WorldRegistry


@pytest.mark.parametrize("changed", [False, True])
async def test_verifier_replays_retained_data_and_rejects_changed_world_before_target_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: bool
) -> None:
    out = tmp_path / "out"
    scenario = tmp_path / "scenario.json"
    source = tmp_path / "source.json"
    scenario_ref = {"id": "replay", "name": "Replay", "description": "Replay the retained order"}
    scenario.write_text(
        json.dumps(
            {
                **scenario_ref,
                "target": {"type": "python", "factory": "test_only:target"},
                "world": {"generate": {"order": {"name": "order"}}},
                "script": [
                    {"capture": {"name": "initial", "reader": "ledger"}},
                    {"user": "Please check my order"},
                    {"agent": True},
                ],
                "checks": [{"type": "reply_contains", "text": "confirmed"}],
            }
        )
    )
    source.write_text(
        json.dumps(
            {
                "format": "simulhausen-transcript/1",
                "scenario": scenario_ref,
                "thread_id": "c0a845d5-9064-48f0-b401-bce133ee29c6",
                "simulhausen_version": "0.4.0",
                "world_seed": 123,
                "generated_inputs": {"order": "retained"},
                "snapshots": [{"name": "initial", "reader": "ledger", "step": 0, "value": ["retained"]}],
                "stop_reason": "script_end",
            }
        )
    )
    ledger: list[JsonValue] = []
    calls: list[str] = []

    def generate(_, __):
        pytest.fail("the generator ran instead of replaying the source inputs")

    def initialize(inputs):
        ledger.append(inputs["order"])
        if changed:
            ledger.append("new row")

    def reply(_):
        assert json.loads((out / "repeat-verification.json").read_bytes())["verified_before_input"] is True
        calls.append("called")
        return "confirmed"

    def observe() -> list[JsonValue]:
        return ledger

    world = WorldRegistry(generators={"order": generate}, initialize=initialize, observations={"ledger": observe})
    monkeypatch.setattr(play, "_world_registry", lambda _: world)
    monkeypatch.setattr(harbor_verify, "build_target", lambda _: sim.function_adapter(reply))
    args = argparse.Namespace(
        scenario=scenario,
        replay=source,
        out=out,
        attempt_id="repeat",
        contract="ledger/v1",
        snapshot="initial",
        reader="ledger",
    )

    if changed:
        with pytest.raises(ValueError, match="actual initial world does not match"):
            await harbor_verify.verify(args)
        assert calls == []
        assert not (out / "reward.json").exists()
    else:
        await harbor_verify.verify(args)
        assert calls == ["called"]
        replayed = json.loads((out / "transcript.json").read_bytes())
        assert replayed["world_seed"] == 123
        assert replayed["generated_inputs"] == {"order": "retained"}
        assert replayed["snapshots"][0]["value"] == ["retained"]
        assert json.loads((out / "reward.json").read_bytes()) == {"reward": 1}

    proof = json.loads((out / "repeat-verification.json").read_bytes())
    assert proof["verified_before_input"] is not changed
    assert (proof["initial_world_sha256"] == proof["expected_world_sha256"]) is not changed
