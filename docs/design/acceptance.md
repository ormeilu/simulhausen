# How to verify a scenario-testing installation

The release control is a duplicate refund. The target acknowledges both requests in both variants. A single database transaction is a pass and two transactions are a failure. A passing response string alone cannot distinguish the two implementations.

| Behavior | Exercise | Evidence to inspect |
| --- | --- | --- |
| Local and CI execution | Collect [refund-once.toml](../../examples/refund-once.toml) with pytest. Run [the Harbor control](../../examples/harbor/check_refund.sh) on a Docker host. | The same declaration produces three snapshots. The last check identifies the duplicate transaction after teardown. |
| Background work and participants | Run [delayed-delivery.toml](../../examples/delayed-delivery.toml) with the example target importable. | Addressed messages, generated order, scheduled dispatch, crossed timer and completed job. |
| External data and custom checks | Run [the HTTP world test](../../tests/test_external_world_http.py) and [the registered checks tests](../../tests/test_registered_checks.py). | Concurrent attempts use separate data. The verifier can regrade the retained evidence after both HTTP services stop. |
| Release decision | Exercise the [pytest policy](../../tests/test_policy.py), [judge outage control](../../tests/test_pytest_plugin.py) and [published release](../../tests/test_ci_suites.py). Compare the [merge job](../../.github/workflows/ci.yml) and [nightly job](../../.github/workflows/nightly-scenarios.yml). | Critical failures, per-case attempts and verification coverage are explicit. A process-level pytest failure or a missing required manifest still blocks CI. The compact GitLab note links to the affected attempt when its evidence is archived. |
| Private runner | Start the [registered runner](../runner.md) behind a disposable relay. Hold a target call, confirm the live call in the browser, disconnect the relay, allow the target to finish, then reconnect using the same spool. | The server initially retains only the prefix. After delivery, compare every offset and artifact digest with the spool. The execution counter stays at one. |
| Installation and upgrade | Follow the [deployment guide](../../deploy/README.md) for each platform. Run the browser check below before and after replacing the image. | Open the same run and revision, check the criterion and trace, and compare persisted evidence digests across the upgrade. |
| Human calibration | Record the human verdict on a completed attempt and regrade its saved transcript. Under **Judge reviews**, compare both verdicts with the human label. | The original result remains available, and the downloadable review refers to evidence with immutable hashes. |

## Rust installation browser check

[installation.mjs](../../admin-rust/tests/browser/installation.mjs) drives headless Chromium against the installed Rust application. Use a disposable installation and a test project. The provision step creates a runner credential, a scenario and a published revision. Install the locked dependencies with `npm ci` in `admin-rust/`, and run the commands below from that directory.

Supply `TEST_APP_URL`, `ADMIN_EMAIL` and `ADMIN_PASSWORD` for the test installation, and set `TEST_STATE_DIR` to an existing directory with mode 0700. Set `CHROMIUM` to the Chromium executable if it differs from `/usr/bin/chromium`. The project defaults to `demo` and the environment to `refund`. Override them with `ADMIN_PROJECT_SLUG` and `TEST_ENVIRONMENT`, and use the same environment in the runner registry.

1. Run `node tests/browser/installation.mjs provision`. Chromium signs in, registers the environment and runner, imports the TOML control, saves a draft, publishes it and queues a run. It stores the one-time runner token with mode 0600 and records the run and revision paths.
2. Execute the assigned scenario using the runner registration in the [deployment walkthrough](../../deploy/README.md#run-the-refund-scenario) and the saved token. Set `allow_duplicate = true` for the failing control, or `false` for the passing control.
3. Run `node tests/browser/installation.mjs report`. The script opens the completed run and checks the verdict, three snapshots, final refund rows, execution trace and recorded dialogue. It saves a screenshot in the state directory. Set `TEST_EXPECTED_STATUS=pass` for the passing control.
4. The `regrade`, `repeat` and `execute` modes submit actions from the source report. After the runner processes an action, set `TEST_OPERATION` to that action and run `report` to inspect it. Repeat requires a registered initial-world contract. To test human calibration, run `review` after completing the duplicate control and its regrade. The `table-layout` mode exercises sorting and column resizing in the project tables.

To check follow-up provenance on a disposable [local installation](../../admin-rust/README.md#run-locally), use an empty private `TEST_STATE_DIR` and run `node tests/browser/installation.mjs provenance`. This mode provisions its own fixture, submits the three actions from the source report, and posts controlled finish metadata and artifacts through the runner API. It verifies the recorded comparison and keyboard navigation back to the source report at 1360px and 390px in both themes. The state directory contains a screenshot of each comparison.

### Upgrade and restore

1. Before replacing the Rust image or restoring the installation, run `node tests/browser/installation.mjs capture` after the runner has completed. It verifies the report and records SHA-256 digests of the published revision, run manifest and downloaded evidence files.
2. Back up the database and evidence store at the same point in time. Keep the application key. Upgrade the disposable installation using the [deployment guide](../../deploy/README.md), or start a separate installation from the backup. Set `TEST_APP_URL` to the replacement or restored instance. Reuse the same state directory, test account and project slug.
3. Run `node tests/browser/installation.mjs restore`. It signs in, opens the same run and verifies the report again, then compares the downloaded evidence and revision digests against the saved record.

Keep the token, storage credentials, transcripts, screenshots and unredacted snapshots inside the test environment. The digest record contains project-relative paths and checksums.

## Historical PHP acceptance

The former `admin/tests/browser/installation.mjs` exercised the PHP and Vue deployment. Its selectors and state files belong to that deployment. For a PHP-to-Rust upgrade, keep the old database and evidence backup together. Use the Rust browser check on the upgraded instance and compare historical revision and artifact downloads against the backup. The [Rust installation tests](../../admin-rust/tests/install.rs) exercise migration of the PHP schema, accounts and evidence references with dedicated fixtures.
