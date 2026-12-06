# Registered deterministic checks

A team can install a Python package that supplies deterministic checks for declarative
scenarios. For example, a refund test can judge the number of committed refunds from a
captured ledger projection. The scenario selects an alias and supplies JSON parameters.

Register the check in the developer package's `pyproject.toml`.

```toml
[project.entry-points."simulhausen.checks"]
single-refund = "refund_checks.ledger:single_refund"
```

The check receives a `ScenarioState` reconstructed from the transcript. `params` is a
JSON object and `snapshot` is a `WorldSnapshot` or `None`. Return `True` for a pass,
`False` for a failure, or `None` if the evidence cannot establish a verdict. The function
is synchronous and should use the supplied evidence to keep regrading reproducible.

```python
from pydantic import JsonValue

from simulhausen import ScenarioState
from simulhausen.harbor.transcript import WorldSnapshot


def single_refund(
    state: ScenarioState,
    *,
    params: dict[str, JsonValue],
    snapshot: WorldSnapshot | None,
) -> bool | None:
    if snapshot is None or not isinstance(snapshot.value, list):
        return None
    order = params["order"]
    rows = [row for row in snapshot.value if isinstance(row, dict) and row.get("order") == order]
    return len(rows) == 1
```

Run it during the scenario by adding a capture and then a check to the script.

```toml
[[scenarios.script]]
capture = { name = "after-refund", reader = "refund_transactions" }

[[scenarios.script]]
check = { type = "registered", check = "single-refund", name = "One committed refund", snapshot = "after-refund", params = { order = "1042" } }
```

A script check sees only the messages and tool evidence recorded before its checkpoint.
An entry in the scenario's final `checks` list sees the whole dialogue. In both places
`snapshot` selects one previously captured value. A missing or later capture, an
unavailable or ambiguous alias, or an exception from the handler makes that criterion
inconclusive. Other checks still run. The report records the provider's distribution,
version and entry point when the alias resolves to a package.

Install the developer package where grading runs. For a generated Harbor task, include the
package in its image.

```sh
simulhausen harbor export scenarios.toml --output-dir tasks --pip 'my-refund-checks==1.2.3'
```

The verifier resolves imports from its installed package metadata. The Harbor agent-phase
copy keeps the checkpoint position and strips its private arguments. With the check
package installed locally, grade a saved transcript using the same verifier scenario.

```sh
simulhausen harbor judge --scenario scenarios.toml --id refund-once --transcript transcript.json --out regrade
```
