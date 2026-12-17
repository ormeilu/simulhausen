# simulhausen

Framework-independent simulation testing for AI agents. Test Python functions, framework adapters or HTTP
targets with scripted steps, deterministic checks and optional model providers. See `README.md` and
`docs/model-providers.md` for the public contracts.

## Working here

- For scenario-platform work, use the [completion plan](docs/development/scenario-platform-plan.md)
  and the [project skill inventory](docs/development/agent-skills.md). Rust changes in
  `admin-rust/` use `deslop-please` before and after the edit. React changes use the
  project copies of Impeccable and the relevant Vercel guidelines.

- Gate before every commit: `just ci` (ruff, ruff format check, ty, pytest with coverage). `just precommit` runs
  the prek hooks.
- English is the default product language. Ship English and Russian together for every new UI label,
  validation message, accessible name, and human-readable report. Use the existing message catalogs,
  localize complete messages with named placeholders, and test both locales.
- Keep code, documentation and model prompts in English. Preserve user content, recorded evidence,
  protocol values, machine-readable reports and identifiers verbatim. See [localization](docs/development/localization.md).
- Python 3.12 is the floor and ty targets it, so 3.13+ stdlib APIs fail the gate. PEP 695 generics and `type`
  aliases are fine.
- The base runtime depends only on Pydantic and Rich. Keep framework imports lazy and vendor-specific models
  inside their optional integrations. Use portable evidence records across adapters, reports and replay.
  Verify changes on the built wheel without Agno, HTTPX or the development dependency groups.

## Tests

- Tests never call a live model. Pass a scripted `ModelProvider`, subclass `UserSimulatorAgent` / `JudgeAgent`, or
  monkeypatch `simulhausen.agents.Agent` with a stub whose `arun` returns `SimpleNamespace(content=...)`.
- `simulhausen.collector` and the `configure()` dataclass are process globals; the autouse fixture in
  `tests/conftest.py` resets both around each test. Its autouse `cache_dir` fixture points the response cache at a
  per-test temporary directory, so no test touches `~/.cache/simulhausen`.
- `addopts` carries `-p no:simulhausen` on purpose: the entry-point plugin would import the package before
  coverage starts. Plugin behaviour is tested through `pytester.runpytest_subprocess`, where the entry point loads
  normally.
- `examples/` has its own `pytest.ini` and calls a real model (`OPENAI_API_KEY=... uv run --with openai pytest
  examples`); CI only lints and type-checks it.

## Semantics to keep consistent

- Status rules live in `ScenarioResult.status` (`types.py`): PASS; FAIL; WARN when the harness broke
  (`SimulationHarnessError`) or criteria came back inconclusive with none failed. Pass rate is
  PASS / (PASS + FAIL). `reporting.py` and the README describe the same rules, so a change touches all three.
- `has_tool_call` and friends count only clean executions (no error, not paused), matching agno's
  `ToolCallScorer`.
- Prompt text in `prompts.py` goes to the model verbatim (hence its E501 exemption). A wording change is a
  behaviour change: commit it as `feat:` or `fix:` so it reaches the changelog.
- Untrusted data (transcript, RAG references, tool results, additional context) reaches the judge only through
  `_fence()` in `agents.py`.
- The response cache (`_cache.py`) wraps the helper agents at the runner's call sites (`_helper_call`), keyed by
  the agent's `cache_fingerprint()` plus the call's arguments and the state. A new `UserSimulatorAgent` /
  `JudgeAgent` option that changes what the model is asked or answers goes into `cache_fingerprint()` (or into the
  call's arguments), or reruns replay stale answers. A subclass with hidden state sets `cacheable = False`.

## Licensing

Apache-2.0. `NOTICE` credits LangWatch Scenario, whose API and prompts this package adapts. Anything else ported
from upstream (`github.com/langwatch/scenario`, `python/scenario/`) gets a line in `NOTICE`.

## Releasing

release-please owns versions and the changelog: `pyproject.toml`'s version, the `simulhausen` entry in `uv.lock`,
`CHANGELOG.md` and `.release-please-manifest.json` change only through its Release PR.

- Commit types drive the bump (Conventional Commits): `fix:` patch, `feat:` minor, `feat!:` / `BREAKING CHANGE:`
  minor while below 1.0 (`bump-minor-pre-major`). `feat`, `fix`, `perf`, `revert`, `docs` and `deps` reach the
  changelog; `refactor`, `test`, `ci` and `chore` stay hidden.
- Every push to `main` updates the open Release PR. Merging it tags `v<version>`, creates the GitHub release, and
  `.github/workflows/release.yml` re-runs the tests, builds and publishes to PyPI through Trusted Publishing
  (environment `pypi`; the publisher is registered for `release.yml`, so the file keeps that name).
- A release PR opened with `GITHUB_TOKEN` gets no CI run of its own; its only changes are the version and the
  changelog, and the release job runs the tests again before publishing.
- To force a version, add a `Release-As: x.y.z` footer to a commit on `main`.
