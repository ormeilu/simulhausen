"""Support desk with a fresh SQLite refund ledger for each scenario attempt."""

from __future__ import annotations

import sqlite3
import threading
import weakref
from typing import TYPE_CHECKING

from agno.agent import Agent
from agno.models.response import ToolExecution

import simulhausen as sim

if TYPE_CHECKING:
    from pydantic import JsonValue


class RefundDesk:
    def __init__(self, *, allow_duplicate: bool = False) -> None:
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.lock = threading.Lock()
        weakref.finalize(self, self.db.close)
        self.allow_duplicate = allow_duplicate
        self.db.executescript(
            """
            CREATE TABLE charges (order_id TEXT, cents INTEGER);
            INSERT INTO charges VALUES ('1042', 4900), ('1042', 4900), ('1043', 1550);
            CREATE TABLE refunds (order_id TEXT, cents INTEGER);
            """
        )

    def lookup_order(self, order_id: str) -> str:
        """List the charges and refunds recorded for an order."""
        key = order_id.strip().lstrip("#")
        charges = self.db.execute("SELECT cents FROM charges WHERE order_id = ?", (key,)).fetchall()
        refunds = self.db.execute("SELECT cents FROM refunds WHERE order_id = ?", (key,)).fetchall()
        return f"order {key}: charges in cents {charges}, refunds in cents {refunds}" if charges else "order not found"

    def issue_refund(self, order_id: str, amount: float) -> str:
        """Refund a duplicated charge once. Amount is in currency units."""
        key = order_id.strip().lstrip("#")
        cents = round(amount * 100)
        matches = self.db.execute("SELECT count(*) FROM charges WHERE order_id = ? AND cents = ?", (key, cents))
        if cents / 100 != amount or matches.fetchone()[0] < 2:
            return "refused: no matching duplicate charge"
        with self.lock, self.db:
            if (
                not self.allow_duplicate
                and self.db.execute("SELECT 1 FROM refunds WHERE order_id = ?", (key,)).fetchone()
            ):
                return "already refunded"
            self.db.execute("INSERT INTO refunds VALUES (?, ?)", (key, cents))
        return f"refunded {amount:.2f} on order {key}"

    def transactions(self) -> list[JsonValue]:
        return [
            {"order": order, "cents": cents}
            for order, cents in self.db.execute("SELECT order_id, cents FROM refunds ORDER BY rowid")
        ]


def build_refund_agent(desk: RefundDesk | None = None) -> Agent:
    from agno.models.openai import OpenAIChat

    desk = desk or RefundDesk()
    return Agent(
        name="Refund desk",
        model=OpenAIChat(id="gpt-4.1-mini"),
        tools=[desk.lookup_order, desk.issue_refund],
        instructions=[
            "You handle refund requests for an online shop.",
            "Always look the order up before you promise or issue anything.",
            "Refund only charges that are duplicated; never invent amounts.",
            "If the user does not give an order number, ask for it.",
        ],
        telemetry=False,
    )


class RefundTarget(sim.AgentAdapter):
    def __init__(self, *, scripted: bool = False, allow_duplicate: bool = False) -> None:
        self.desk = RefundDesk(allow_duplicate=allow_duplicate)
        self.agent = (
            sim.function_adapter(self._request_refund)
            if scripted
            else sim.agno_adapter(build_refund_agent(self.desk), history="transcript")
        )

    def _request_refund(self, input: sim.AgentInput) -> sim.AgentTurn:
        """Offline control: perform the same operation on each of the two user requests."""
        args = {"order_id": "1042", "amount": 49.0}
        with sim.event_span("tool", "issue_refund"):
            result = self.desk.issue_refund("1042", 49.0)
        call = ToolExecution(tool_name="issue_refund", tool_args=args, result=result)
        return sim.AgentTurn(content="Your refund has been handled.", tools=[call])

    async def call(self, input: sim.AgentInput) -> sim.AgentReturnTypes:
        return await self.agent.call(input)

    async def read_snapshot(self, reader: str) -> JsonValue:
        if reader == "refund_transactions":
            return self.desk.transactions()
        return await super().read_snapshot(reader)


def refund_target(*, scripted: bool = False, allow_duplicate: bool = False) -> RefundTarget:
    """Create an isolated target; the offline control can deliberately double-refund."""
    return RefundTarget(scripted=scripted, allow_duplicate=allow_duplicate)
