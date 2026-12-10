"""Offline target for exercising evidence exports with entirely synthetic data."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from agno.models.response import ToolExecution

import simulhausen as sim

if TYPE_CHECKING:
    from pydantic import JsonValue

ACCOUNT = 'synthetic-é"\n🧪-account'


def ledger() -> dict[str, JsonValue]:
    return {
        "customer": {"id": ACCOUNT, "name": "pass", "status": 1, "handle": "internal_event_tag", "number": 739421},
        "public": "retained ledger entry",
        "numeric_echo": 739421.0,
    }


def lookup(_: sim.AgentInput) -> sim.AgentTurn:
    with sim.event_span("tool", "internal_event_tag"):
        row = ledger()
    with sim.event_span("tool", "lookup_ledger"):
        return sim.AgentTurn(
            content=f"Serialized evidence: {json.dumps(row, sort_keys=True)}",
            tools=[
                ToolExecution.from_dict(
                    {"tool_name": "lookup_ledger", "tool_call_id": ACCOUNT, "tool_args": row, "result": row}
                )
            ],
        )


class EvidenceTarget(sim.AgentAdapter):
    def __init__(self, *, echo_only: bool) -> None:
        self.echo_only = echo_only

    async def call(self, input: sim.AgentInput) -> sim.AgentTurn:
        if self.echo_only:
            return sim.AgentTurn(
                content=f"Other case echoes {json.dumps(ACCOUNT)} and +7.394210e+05",
                tools=[ToolExecution(tool_name="lookup_ledger", tool_call_id=ACCOUNT, result="Observed 739421.0")],
            )
        return lookup(input)

    async def read_snapshot(self, reader: str) -> JsonValue:
        if reader == "ledger":
            return {"public": "retained ledger entry"} if self.echo_only else ledger()
        return await super().read_snapshot(reader)


def target(*, echo_only: bool = False) -> EvidenceTarget:
    return EvidenceTarget(echo_only=echo_only)
