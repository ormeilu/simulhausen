from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from simulhausen.events import _attempt, _set_verdict, _span
from simulhausen.harbor.judge import _grade_transcript, prepare_judge, write_judge_outputs
from simulhausen.harbor.play import _dialogue, build_simulator
from simulhausen.harbor.spec import load_scenarios
from simulhausen.harbor.targets import build_target
from simulhausen.harbor.transcript import read_transcript, write_json, write_play_outputs

if TYPE_CHECKING:
    from simulhausen.adapters import AgentAdapter
    from simulhausen.harbor.transcript import Transcript
    from simulhausen.world import AttemptWorld


def _hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


async def verify(args: argparse.Namespace) -> None:
    spec = load_scenarios(args.scenario)[0]
    source = read_transcript(args.replay)
    snapshot = next((item for item in source.snapshots if item.name == args.snapshot), None)
    if snapshot is None:
        raise ValueError(f"source attempt did not retain initial snapshot {args.snapshot!r}")
    expected = _hash(snapshot.value)
    spec.require_gradable()
    judge = prepare_judge(spec, None)
    adapter = build_target(spec.target or {})
    simulator = build_simulator(spec, None) if spec.uses_simulator() else None
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    def progress(transcript: Transcript) -> None:
        write_play_outputs(out, transcript)

    async def before_input(adapter: AgentAdapter, world: AttemptWorld) -> None:
        observed = _hash(await world.read_snapshot(args.reader, adapter))
        verified = observed == expected
        reason = (
            "actual initial world does not match the source attempt; no target input was sent" if not verified else None
        )
        write_json(
            out / "repeat-verification.json",
            {
                "contract": args.contract,
                "snapshot": args.snapshot,
                "reader": args.reader,
                "initial_world_sha256": observed,
                "expected_world_sha256": expected,
                "verified_before_input": verified,
                "reason": reason,
            },
        )
        if reason is not None:
            raise ValueError(reason)

    with _attempt("run", out / "events"):
        with _span("phase", "play"):
            transcript = await _dialogue(
                spec,
                spec.target or {},
                adapter,
                simulator,
                progress,
                keep_dialogue_on_cancel=True,
                replay=source,
                before_input=before_input,
            )
        progress(transcript)
        with _span("phase", "grade"):
            judgement = await _grade_transcript(spec, transcript, judge=judge)
        _set_verdict(judgement.status)
    judgement.result.attempt_id = args.attempt_id
    write_judge_outputs(out, judgement)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--attempt-id", required=True)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--reader", required=True)
    args = parser.parse_args(argv)
    asyncio.run(verify(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
