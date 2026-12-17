# Pull runner

The SDK runner pulls attempts from an admin application into a private test environment. One runner token owns one serial worker. The worker keeps a SQLite spool, executes each claimed job at most once, and reconnects without replaying a target.

Start it with a developer-owned configuration file:

```bash
SIMULHAUSEN_RUNNER_TOKEN=... python -m simulhausen.remote_runner --config runner.toml
```

Use `--once` to flush saved work and claim at most one job. The normal mode also sends `POST /api/runner/heartbeat` with an empty JSON object every `heartbeat_interval` seconds.

## Configuration

```toml
[runner]
url = "https://simulhausen.example.test"
token_env = "SIMULHAUSEN_RUNNER_TOKEN"
environment = "refund-test"
state_dir = "runner-state"
poll_interval = 1.0
heartbeat_interval = 10.0
request_timeout = 30.0
event_batch_size = 100
event_batch_bytes = 4194304

[environments.refund-test]
backend = "local" # local or harbor

[environments.refund-test.targets.correct]
type = "python"
factory = "my_project.refund:refund_target"
scripted = true
allow_duplicate = false
repeat_contract = "fresh-refund-ledger/v1"
repeat_initial_snapshot = "initial"
repeat_initial_reader = "refund_transactions"

[environments.refund-test.targets.duplicate]
type = "python"
factory = "my_project.refund:refund_target"
scripted = true
allow_duplicate = true

[environments.refund-test.targets.http]
type = "agentos"
base_url = "http://agent-api:7777"
agent_id = "support"
stream = false

[environments.refund-test.judges.candidate]
model = "http-openai:gpt-4.1-mini"

[environments.refund-test.suites.refund-code]
command = ["uv", "run", "pytest", "tests/test_refund.py"]
cwd = ".."
env_passthrough = ["BILLING_TEST_URL"]
```

Install `simulhausen[http]` in the runner for HTTP targets and direct helper models. For legacy Agno model
strings, install `simulhausen[agno]` and the vendor SDK in each environment that plays or grades a dialogue.
See [model providers](model-providers.md) for task image requirements.

A scenario selects a target only by name:

```toml
target = { type = "registered", name = "correct" }
```

Admin data cannot supply Python imports, factory arguments, target URLs, commands, or model strings. Repeat settings are removed before the target factory is called. The manifest records the selected registration and its SHA-256 digest.

A registered suite is selected by `manifest.suite = "refund-code"`. The runner appends `--sim-events`, `--sim-report`, and `--sim-report-md` to the fixed command. It saves the subprocess output and any JSON and Markdown reports that pytest produced.

| pytest exit | Attempt status |
| --- | --- |
| 0 | PASS |
| 1 | FAIL, including an independent failed unit test |
| 2, 3, 4, 5 | Unverified: interrupted, internal error, usage error or no tests collected |
| Signal or other exit | Unverified |

Registered pytest and Harbor subprocesses inherit `PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR` and `SYSTEMROOT` when present. Add required variables by name under the registration's `env_passthrough`. Harbor also receives variables named in its `env` list for the exported task. The runner excludes its default and configured bearer variables and any allowed value containing either credential.

For Harbor, set `backend = "harbor"` and provide the command and task-image settings:

```toml
[environments.refund-test.harbor]
command = ["harbor", "run", "-p", "{tasks}", "-a", "nop", "--job-name", "{job_id}", "-y"]
mode = "verifier"
simulhausen_spec = "simulhausen @ https://github.com/ormeilu/simulhausen/archive/<commit>.tar.gz"
pip = ["my-refund-runtime==1.0.0"]
env = []
env_passthrough = ["OPENAI_API_KEY"] # only variables the command and task need
# compose = "harbor-compose.yaml" # optional, relative to this file
```

The runner exports the resolved scenario into a fresh task directory and runs the command in a private working directory. `{tasks}` and `{job_id}` are the only substitutions. Keep Harbor's default `jobs` directory and one trial per job. The runner follows readable agent and verifier JSONL streams during execution and collects the mounted artifacts after Harbor tears down the trial. On rootful Docker, configure the main task service to run as the runner's UID and GID (for example, `services.main.user: "1000:1000"` in the registered Compose file) so the runner can read the SDK's private event files live. Otherwise it collects them after Harbor fixes their ownership at teardown.

To run code from a working checkout, build its wheel with `uv build --wheel --out-dir dist`. Serve that wheel, and any target factory wheel, from a private artifact location reachable by the Docker build. Register the URL to each exact wheel:

```toml
simulhausen_spec = "simulhausen @ https://artifacts.example.test/builds/abc123/simulhausen-0.4.0-py3-none-any.whl"
pip = ["my-refund-runtime @ https://artifacts.example.test/builds/abc123/my_refund_runtime-1.0.0-py3-none-any.whl"]
```

Use the wheel filenames produced by your build. A local checkout or wheel path on the runner host is outside the task build context.

## Repeat and regrade

`execute` builds a fresh target and world. `repeat` requires `repeat_contract` and `repeat_initial_snapshot` in the trusted registration. The source attempt must retain that snapshot. Before the first target input, the runner restores the saved world seed and generated inputs, reads the snapshot through `repeat_initial_reader` (defaults to the snapshot name), and compares its SHA-256 with the source. A missing contract, changed registration, missing evidence, or different realized state rejects the repeat. Harbor repeat requires `mode = "verifier"` with the `nop` agent. The verifier saves the initial-state comparison as `repeat-verification.json`. A mismatch ends the attempt as unverified before the dialogue starts.

`finish.metadata` reports `repeatable`, `repeat_verified`, `repeat_contract`, `initial_world.sha256`, `world_seed`, `generated_inputs`, and the scenario, criteria, checks, judge, and application versions. Admin should offer repeat only when `repeatable` is true.

`regrade` grades saved evidence locally, including for Harbor environments. A new scenario revision can change pinned criteria. `inputs.judge_alias` selects a model from `[environments.<name>.judges]` for judge calibration. Regrade receives a new job and attempt ID and retains the original inputs byte for byte as `source-manifest.json` and `source-transcript.json`.

## Delivery and recovery

The runner implements these endpoints under `/api/runner` with bearer authentication:

- `POST /claim` with a stable `request_id`. A timeout reuses the ID; an empty 204 or a durably saved positive claim rotates it.
- `POST /jobs/{job_id}/events` with a stream ID, zero-based offset, and raw event objects. Batches retry after disconnection.
- `PUT /jobs/{job_id}/artifacts/{name}` with raw bytes. Names are flat and artifacts are immutable.
- `POST /jobs/{job_id}/finish` with `status`, `reason`, and `metadata`.
- `GET /jobs/{job_id}/inputs/{name}` for source artifacts authorized by the claim.

Every job saves the exact `scenario.toml` or `scenario.json` bytes, `manifest.json`, `events.jsonl`, and the available transcript, snapshots, result, trajectory, and backend reports. Live event batches are bounded by both event count and serialized request size. Laravel accepts up to 500 events and 4 MiB per request. A finish is held until the admin acknowledges every event and artifact. After a lost finish response, the runner sends the same stored result again before claiming more work.

Each active worker holds an exclusive POSIX file lock on its local spool. The operating system releases it when the process exits. The continuous worker retries transport failures, HTTP 408, 425, 429 and server errors with a delay. A permanent delivery error stops the worker and leaves the pending evidence on disk.

Cancellation records an unverified finish. A process restart marks any unfinished claimed job unverified and delivers its buffered records without starting the target again. A new job ID always gets a separate execution and attempt.
