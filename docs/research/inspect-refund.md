# Inspect AI and the duplicate-refund fixture

On pi-home (Linux aarch64, Python 3.13.5, uv 0.12.13, Inspect AI 0.3.294), a custom Inspect scorer detected a second refund even though both targets gave the same two replies. The solver reused the example's SQLite `RefundDesk`, both scripted user requests and all three expected ledger snapshots. It supplied the scripted acknowledgment directly. Both evaluation logs recorded empty model usage with `mockllm/model`. [Refund desk](../../examples/refund_agent.py) · [Scenario](../../examples/refund-once.toml) · [Inspect solvers](https://inspect.aisi.org.uk/solvers.html) · [Custom scorers](https://inspect.aisi.org.uk/custom-scorers.html)

| Target | Refund rows before / after first / after repeat | Ledger score | Accuracy | Log status | CLI exit |
|---|---|---|---:|---|---:|
| Idempotent | 0 / 1 / 1 | C | 1.000 | success | 0 |
| Allows duplicates | 0 / 1 / 2 | I | 0.000 | success | 0 |

Each row was a 4,900-cent refund on order 1042. Both completed logs held the four dialogue messages, including “Your refund has been handled.” twice. The solver explicitly recorded the snapshots in sample metadata and emitted a transcript event after each request. The logs preserved that evidence, the parent/child spans, the score and its row-count explanation. Rescoring the duplicate log in a fresh process reproduced `I` and `0.000` from the saved snapshots. A shell gate using only the default evaluation exit code accepted both variants. [Log API](https://inspect.aisi.org.uk/eval-logs.html) · [Rescoring](https://inspect.aisi.org.uk/scoring-workflow.html)

**While the second call waited**, `inspect ctl sample show` reported a running sample at 18 seconds. The messages command returned the first request, acknowledgment and second request. The full events command returned 12 events, including the first ledger snapshot and unmatched span starts for `request-2` and its child `target.call`, with timestamps and parent IDs. The compact events table omitted those span names. Reading the on-disk `.eval` through `read_eval_log` at that same point returned `started` and zero samples. Releasing the call let the run finish with accuracy 1.000. The target spans came from the two explicit annotations below. The SQLite call produced no tool event. This experiment exercised the terminal control channel; the browser viewer and abrupt process death were outside the run. [Control channel](https://inspect.aisi.org.uk/control-channel.html) · [Live viewer](https://inspect.aisi.org.uk/log-viewer.html#live-view)

## Reproduce

Copy the two linked example files into a fresh directory, save the task below as `refund_eval.py`, and run these Bash commands there. The extraction keeps the ledger class and its standard-library imports so the task runs with Inspect alone.

```bash
{ head -n 7 refund_agent.py; sed -n '/^class RefundDesk:/,/^def build_refund_agent/{ /^def build_refund_agent/!p; }' refund_agent.py; } > desk.py
export XDG_DATA_HOME="$PWD/data" XDG_STATE_HOME="$PWD/state"
irun() { uv run --with inspect-ai==0.3.294 "$@"; }

irun inspect eval refund_eval.py --model mockllm/model -T duplicate=false --log-dir correct
irun inspect eval refund_eval.py --model mockllm/model -T duplicate=true --log-dir duplicate
irun python - duplicate/*.eval <<'PYTHON'
import sys
from inspect_ai.log import read_eval_log
sample = read_eval_log(sys.argv[1]).samples[0]
print([m.text for m in sample.messages], sample.metadata, sample.scores)
PYTHON
irun inspect score duplicate/*.eval --scorer refund_eval.py@ledger --action overwrite --output-file rescored.eval

irun inspect eval refund_eval.py --model mockllm/model -T hold=true --log-dir live &
eval_pid=$!
until test -f blocked; do kill -0 "$eval_pid" || exit 1; sleep 0.25; done
irun inspect ctl sample show refund refund-once
irun inspect ctl sample messages refund refund-once --content
irun inspect ctl sample events refund refund-once --type all --from-start --full --json
irun python -c 'from glob import glob; from inspect_ai.log import read_eval_log; log=read_eval_log(glob("live/*.eval")[0]); print(log.status, len(log.samples or []))'
touch release
wait "$eval_pid"
```

<details>
<summary>Inspect task used for the experiment</summary>

```python
import asyncio
import tomllib
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.log import transcript
from inspect_ai.model import ChatMessageAssistant, ChatMessageUser, ModelOutput
from inspect_ai.scorer import CORRECT, INCORRECT, Score, Scorer, accuracy, scorer
from inspect_ai.solver import solver
from inspect_ai.util import span

from desk import RefundDesk

scenario = tomllib.loads(Path("refund-once.toml").read_text())["scenarios"][0]
requests = [step["user"] for step in scenario["script"] if "user" in step]
expected = [check["expected"] for check in scenario["checks"]]
ack = "Your refund has been handled."


@solver
def play(duplicate: bool, hold: bool):
    async def solve(state, generate):
        desk = RefundDesk(allow_duplicate=duplicate)
        observations = [desk.transactions()]
        for i, request in enumerate(requests):
            if i:
                state.messages.append(ChatMessageUser(content=request))
            async with span(f"request-{i+1}"), span("target.call"):
                if hold and i == 1:
                    Path("blocked").touch()
                    while not Path("release").exists():
                        await asyncio.sleep(0.25)
                desk.issue_refund("1042", 49.0)
                state.messages.append(ChatMessageAssistant(content=ack))
            observations.append(desk.transactions())
            transcript().info({"request": i+1, "refunds": observations[-1]})
        state.metadata["observations"] = observations
        state.output = ModelOutput.from_content("scripted", ack)
        return state
    return solve


@scorer(metrics=[accuracy()])
def ledger() -> Scorer:
    async def score(state, target) -> Score:
        rows = state.metadata["observations"]
        return Score(value=CORRECT if rows == expected else INCORRECT,
                     explanation=f"Refund row counts: {[len(r) for r in rows]}")
    return score


@task
def refund(duplicate: bool = False, hold: bool = False):
    return Task(dataset=[Sample(id="refund-once", input=requests[0])],
                solver=play(duplicate, hold), scorer=ledger())
```

</details>
