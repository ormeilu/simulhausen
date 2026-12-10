# Run a published suite in CI

A published release is one JSON file. It contains each selected source record, its revision, the exact TOML or JSON declaration text, and the suite policy. Download it once and use that same file for each CI stage or later replay. The runner needs its normal Python dependencies and local target registrations. The admin application can be offline during execution.

## Download and retain the release

A project administrator can issue a project-scoped read token with `simulhausen-admin app:ci-token PROJECT`. Store the token as a masked CI secret. Pin the suite and release UUIDs in the job. Download the file into a fresh job directory using the HTTPS URL for that release.

```sh
mkdir -p ci-artifacts
curl --fail --silent --show-error \
  --header "Authorization: Bearer $SUITE_TOKEN" \
  --output ci-artifacts/release.download \
  "$ADMIN_URL/api/projects/$PROJECT/suites/$SUITE_UUID/manifest/$RELEASE_UUID" \
  && mv ci-artifacts/release.download ci-artifacts/release.json
```

Archive `ci-artifacts/release.json` as a private CI artifact. In a separate execution job, restore exactly that artifact. Keep access to the project token in the download job. For replay from a separately distributed copy, compare its SHA-256 to a trusted artifact digest from the original job. The declaration checksums in the JSON validate its members. Substituting an entire release requires a separate integrity check against the retained file or its trusted digest.

Run the pytest gate even when the required release artifact could not be downloaded or restored. On GitHub Actions, use `if: always()` on the execution step after setup, or on its job if download is a dependency. With no readable `release.json`, pytest exits nonzero before executing scenarios and writes the unverified gate reason to the requested report and comment paths.

For a private GitHub Actions job that downloads the release and runs pytest, this step retains the inputs and results after a failing gate:

```yaml
- name: Retain the published release and its results
  if: always() && hashFiles('ci-artifacts/*') != ''
  uses: actions/upload-artifact@v7
  with:
    name: published-suite-${{ github.run_id }}-${{ github.run_attempt }}
    path: |
      ci-artifacts/release.json
      ci-artifacts/results.json
      ci-artifacts/comment.md
```

## Register the execution environment

Use the pull runner's registry format. For example, a QA declaration can select `target = { type = "registered", name = "refund-desk" }`. The matching developer-owned `ci/registry.toml` can contain:

```toml
[environments.billing.targets.refund-desk]
type = "python"
factory = "myproject.refunds:refund_target"
world_factory = "myproject.fixtures:refund_world"
```

Install the target package on the worker. Use `world_factory` when the test needs a fresh fixture world. A declaration can select only a registered target by name. Its parameters, Python factory, and optional world factory come from the registry. World operations and named target participants use callbacks in that world's developer-owned registrations. Keep the registry and target package version with the CI configuration.

Local execution requires no admin connection. A target that calls an external API or an LLM still needs access to that service. Fixed messages, deterministic checks and an in-process target can run with networking disabled.

## Run pytest

```sh
pytest --sim-suite=ci-artifacts/release.json \
  --sim-registry=ci/registry.toml --sim-environment=billing \
  --sim-report=ci-artifacts/results.json \
  --sim-report-comment=ci-artifacts/comment.md
```

The command runs just the release by default. Append a path such as `tests/unit` to run regular pytest tests in the same process. An independent failed assertion still fails CI. The JSON report records the original pytest exit code alongside the gate decision. Archive `results.json` even if pytest exits nonzero. Its full attempt records may contain private evidence.

Use `--sim-report-comment-max-bytes` to set the compact comment's UTF-8 byte limit. The limit covers the CI comment file and leaves the JSON and full Markdown artifacts intact.

To archive shareable reports and attempt bundles, use `--sim-export-policy` and fresh output paths.
Keep the release manifest in its private artifact. [Evidence export configuration](evidence-exports.md)

The release supplies the attempt counts, per-case verdict thresholds and suite gate. A rule for a source record's `case_id` takes precedence over a rule for its stable `scenario_id`. Unspecified fields of the chosen rule use the suite defaults. Explicit Git and admin copies with the same stable ID receive separate pytest items and votes. For a declaration containing several scenarios, only the referenced stable ID executes.

Missing or repeated scheduled attempts fail the gate, including cases skipped or deselected by pytest. A completed attempt with an unavailable judge is unverified and is evaluated under the pinned coverage policy. Use `--collect-only` to inspect the inventory without grading. Combining a release with `--sim-trials`, `--sim-gate` or `--sim-benchmark` is a usage error.

The JSON report's `published_suite` object records the suite and release UUIDs, manifest digest, environment and per-case source UUID, stable ID, revision, declaration hash, Git provenance if available, target registration fingerprint and planned attempt count. Join it to the gate and attempt records using `test_id`. The original declarations remain in the retained release artifact.
