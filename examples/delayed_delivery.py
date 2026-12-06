"""A delivery desk and an attempt-local scheduler for delayed-delivery.toml."""

from random import Random

from pydantic import JsonValue

from simulhausen import AgentAdapter, AgentInput, Job, JobStatus, WorldRegistry, function_adapter


def desk() -> AgentAdapter:
    return function_adapter(lambda _: "I asked the warehouse to dispatch your order.")


def world() -> WorldRegistry:
    clock = 0.0
    order: JsonValue = None
    pending: dict[str, float] = {}
    delivered: dict[str, JsonValue] = {}

    def generate(rng: Random, params: dict[str, JsonValue]) -> JsonValue:
        return {"id": f"{params['prefix']}-{rng.randrange(1000, 9999)}"}

    def initialize(inputs: dict[str, JsonValue]) -> None:
        nonlocal order
        order = inputs["order"]

    def start(params: dict[str, JsonValue]) -> str:
        pending["dispatch"] = clock + float(str(params["delay_seconds"]))
        return "dispatch"

    def status(handle: object) -> JobStatus:
        return "completed" if str(handle) in delivered else "pending"

    def collect(handle: object) -> JsonValue:
        return delivered[str(handle)]

    def advance(seconds: float) -> JsonValue:
        nonlocal clock
        clock += seconds
        due = [name for name, scheduled in pending.items() if scheduled <= clock]
        for name in due:
            pending.pop(name)
            delivered[name] = {"dispatched": True}
        return {"timers_crossed": list(due), "jobs_executed": list(due)}

    def warehouse(input: AgentInput) -> str:
        return "The warehouse has dispatched the order." if delivered else "The order is still pending."

    return WorldRegistry(
        generators={"order": generate},
        initialize=initialize,
        observations={"initial_order": lambda: order, "pending_jobs": lambda: list(pending)},
        jobs={"dispatch_order": Job(start, status, collect)},
        advance=advance,
        participants={"warehouse": function_adapter(warehouse)},
    )
