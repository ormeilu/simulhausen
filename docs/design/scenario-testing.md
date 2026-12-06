# Scenario testing across agent frameworks

This document describes intended behavior. The [research review](../research/scenario-testing.md) covers the current implementation and the alternatives considered.

The [glossary](../../GLOSSARY.md) defines the terms used here. Two decisions have separate records: [independent scenario sources](../adr/0001-independent-scenario-sources.md) and [release policy across repeated attempts](../adr/0002-separate-reliability-from-release-policy.md).

## Baseline before implementation (0.4.0, f981c7e)

| Existing behavior | Intended model and a case that distinguishes it |
| --- | --- |
| [ScenarioResult and TrialsResult](../../src/simulhausen/types.py) describe a single execution and a group of trials. [Reporting](../../src/simulhausen/reporting.py) summarizes trial records in its headline. | An attempt belongs to a scenario revision. A suite run can include many revisions with different trial counts. Repeating an easy case 99 times must still leave a failing ordinary case with equal weight in the suite decision. |
| [Script execution](../../src/simulhausen/runner.py) catches a Python assertion as a scenario failure. The [Harbor grader](../../src/simulhausen/harbor/judge.py) also tracks individual deterministic check outcomes. | A criterion produces its own verdict and evidence. A failed refund amount check can coexist with a passed language-quality check. Independently authored final checks should both appear. |
| An [adapter turn](../../src/simulhausen/types.py) can contain collected tool executions. The [HTTP adapters](../../src/simulhausen/http_adapters.py) receive different levels of detail from different targets. | A missing observation has meaning only within the adapter's declared capabilities. A complete log with zero refunds can support a negative check. A reply-only endpoint needs another source of evidence, such as a ledger snapshot. |
| The [pytest hook](../../src/simulhausen/pytest_plugin.py) can turn a session-level tests-failed exit into success in benchmark mode. | The gate applies to simulation outcomes. A permitted share of ordinary scenario failures must still leave an independent failed unit test visible to CI. |

## What a team should be able to do

A developer connects an agent, its test dependencies and its observable events once. QA and domain experts can then write scenarios with initial data, participants, steps and named criteria without writing Python. A developer can run the same declarative scenario from pytest or the CLI. CI can execute it on an isolated environment and explain a merge decision. A self-hosted application later adds visual editing, live runs and access control.

Compatibility with the 0.4 API and report schema may be broken. The design decision is about the new behavior. The implementation can retain useful adapters, contract tests, grading logic and Harbor integration as long as they satisfy it.

## A scenario and one attempt

- **Participants.** Support conversational agents, background jobs and systems with multiple agents. A test can observe a system coordinating its own agents or address independent participants by name. Keep the short simulated-user declaration. A user has a goal, known facts and channels. It sees messages and external events addressed to it. An author may prescribe a message and then give control back to the simulator. The judge may receive additional evidence.
- **Steps.** An author can send a message or event, start a job, change the test world, advance its clock, capture state, or wait for an observable condition within a deadline. The author defines what advancing time means for the workflow and what to assert about due jobs. When available, report timers crossed and jobs actually executed. Keep the real deadline for stalled test execution distinct from simulated time.
- **World.** The developer registers named service clients, mock servers, database fixtures, clocks, generators and snapshot readers. QA supplies parameters. Each attempt gets its own initial data. Support in-process fixtures and test services reachable over HTTP for remote workers. Record the seed and actual generated inputs or an immutable snapshot reference. A seed alone cannot reproduce data after a generator changes.
- **Checks.** Keep LLM judgments per criterion, deterministic checks and checks at intermediate steps. An author can take action between steps independently of checking an outcome. Record individual results for independent final checks so one failed assertion does not hide the rest. A check can use captured state from before and after a step. If a target cannot report tool execution, an empty observation cannot establish “the tool was never executed.” The result must explain what evidence is missing.
- **Framework support.** Provide ready-made adapters and a simple function entry point for custom targets. Publish what each adapter can demonstrate, including conversation or job execution, model calls, requested and completed tool calls, nested agents and live events. Let custom adapters expose capabilities incrementally and use the same contract tests. Voice is outside the initial scope.

## Evidence, reports and repeated runs

Show the active step, elapsed time and the tree of observable model and tool calls while a run is in progress. For a closed API show the last observed request and the boundary of visibility. Persist events during execution and keep completed attempt results when a process is killed. A reviewer can open a failed criterion, inspect the associated messages, calls and world snapshots, and reassess it after the environment is gone.

Expose three distinct actions. **Regrade** evaluates saved evidence. **Repeat with the same data** executes the target again from the recorded initial world. **New attempt** applies the configured generation rules again. Show the data, scenario, target, judge and settings reused or changed, as far as their versions are known. Repeatability of inputs does not guarantee identical model responses.

QA can annotate a mistaken judge verdict with the expected human judgment and reasoning while preserving the original verdict. A collection of these examples lets a team compare a candidate judge model or prompt against human judgments before switching.

Local developers need live output and a readable report. CI needs a machine-readable result, pytest integration and a short MR or PR comment linking to the relevant attempt. Report new failures, fixes and the policy rule that determined the outcome. Mark changes to criteria, judge, scenario or initial data next to the comparison. A pass under a different criterion is insufficient evidence of an agent regression. Keep detailed evidence in the artifact, with field filtering appropriate to the project.

## CI policy

| Question | Decision |
| --- | --- |
| What runs? | A team selects critical scenarios for merge requests and independent repeated trials for nightly runs. Thresholds, number of attempts and selected suites belong to the team. |
| What blocks immediately? | The first product FAIL in a critical scenario blocks merge. Later passes document instability and preserve that failure. A required critical scenario with no verdict also blocks, with the reason “unverified.” |
| How are ordinary scenarios counted? | First evaluate each scenario across its valid attempts against its configured pass threshold. Then give each scenario one vote in the suite, irrespective of how many trials it received. Configure separate suite WARN and FAIL thresholds. |
| What if the judge or test environment fails? | Report harness errors and missing verdicts separately from product failures. Check the required share of scenarios with a verdict independently of their success rate. An unavailable required suite blocks with an unverified result. |
| What does CI see? | A policy WARN is visible and leaves a normal CI job green. A policy FAIL returns a nonzero exit code. Preserve unrelated pytest failures. Show counts and denominators so the reviewer can reconstruct the decision. |

## Scenario ownership and execution

Git and the admin application are equal sources of scenarios. A project may use the agent repository or a separate suite repository. Git scenarios are read-only in the application. Admin-owned scenarios have drafts and published revisions. QA can try a draft immediately and publish a revision explicitly. The visual editor handles the shared declarative format. Arbitrary Python scenarios remain runnable and reportable.

Export keeps a stable scenario ID. Show the provenance of related copies and allow an explicit replacement in a suite. Export alone does not enroll either copy in CI. At run start, record the selected source and exact revision of each suite member and the target version when known. A historical repeat uses the same scenario revisions. Built-in MR creation is optional for the future. File export is sufficient for the first admin release.

Choose execution on the test environment. Support direct local Python, an existing HTTP agent and Harbor as the first managed isolated backend. A Harbor environment can include the target, worker, database and mock services. Keep the simulator and verifier roles distinct. Capture transient evidence before the test environment is removed. Reuse the [existing Harbor example](../../examples/harbor/agentos/README.md) to verify which events and artifacts survive each phase. Evaluate Harbor's server API against the supported version before depending on it.

Local Git-based pytest runs work without the admin application or an account. CI can download and retain an immutable suite before execution. For a private test environment, a team runner can pull jobs from inside the network. A temporary application outage leaves active attempts running. The runner buffers events and results and delivers them after reconnection. Show the last contact time and prevent a disconnected or repeated delivery from starting the attempt twice.

## Two releases and their acceptance checks

### SDK and Harbor

The first end-to-end scenario has a simulated customer ask twice for the same refund. QA edits the declarative scenario and data, a developer runs it locally, and CI runs it on an isolated Harbor environment. A controlled variant that issues two refunds must fail a deterministic criterion against the transaction records even if the agent replies correctly. A correct single-refund variant must pass that check. The report identifies the attempt, calls, state evidence and criterion. A language-quality criterion can be graded separately.

Validate the local report and CI result through their ordinary entry points. Include a mixed pytest run with a failing ordinary test and a run in which the judge is unavailable. Check that the exit code and report explain the corresponding causes. The SDK and Harbor release can ship before the admin application.

### First self-hosted admin release

Use Laravel Rust with Inertia.js and Flux for React for the application and the Python SDK for scenario execution. The team can create, edit, publish, run, follow and compare scenarios, inspect a failed attempt and choose how to repeat it. Support local login and corporate SSO. Project readers inspect runs, authors edit admin-owned scenarios and run permitted test environments, and administrators configure identity, Git access, runners and permissions. Git publication follows repository review rules.

Ship Docker Compose for a one-command local start, a Docker Swarm stack file and a Kubernetes Helm chart using the same versioned application images. Compose supplies a database and persistent artifact volume. A team installation can use an external database and S3-compatible artifact storage. Multiple application instances see the same scenarios, events and reports. The installation platform and the test environment running an agent can be chosen independently.

Verify each installation from login through scenario execution, live progress and the final report. Verify a data-preserving upgrade. On a shared installation, interrupt the application's connection during a run, restore it, and confirm the same attempt has its buffered events and a single final result. Reopening the report should reveal the failed criterion and evidence after the Harbor environment has been removed.

## Implemented SDK path

The [refund declaration](../../examples/refund-once.toml) runs as a pytest item and as a Harbor task. In the
offline control the user sends two fixed messages. Both target variants confirm the refund twice. The
deterministic criterion reads SQLite and distinguishes the variants by the number of committed operations.
A pytest run can link each attempt to its transcript, state snapshots and event stream. A suite policy
decides whether CI can proceed. The Docker smoke test checks the two variants and reopens their evidence
after teardown. These controls exercise the harness without an external model.

The local event format is versioned JSONL. A start record reaches disk before entering the operation.
An adapter can expose nested model and tool calls. The terminal viewer follows these records and preserves
the last observable boundary when the writer disappears. Harbor's play and verifier processes write separate
streams sharing an attempt ID. The SDK keeps the full report and can produce a bounded comment for CI.

## From a published revision to a report

The optional [web application](../../deploy/README.md) runs Laravel Rust, Inertia.js and Flux for React. PostgreSQL holds source revisions, immutable releases, assignments, the live event log and human reviews. Installation determines the evidence store: a persistent local volume for a single-instance quick start, or a shared S3-compatible bucket. Application replicas can serve the same run. The web application and agent run in different processes and may live on different networks.

A Git import reads a tracked scenario file at an exact commit from a registered mirror. The editor manages drafts for admin-owned scenarios. Publishing creates a revision. Exporting and then importing it in Git preserves its stable scenario ID. The two sources have distinct record IDs. A suite can pin either or both. Its immutable release includes the declaration bytes, digests and policy. See the [CI bundle workflow](../ci-suites.md) for running that release without a connection to the admin application.

The [pull runner](../runner.md) claims work from inside the test environment. Its local registry resolves the target, fixtures and permitted test commands. A durable spool holds events, evidence and results until acknowledged. A saved result identifies the scenario revision and the available application version. A human review attaches to the original criterion. Regrading uses the recorded dialogue and observations. Repeating an execution with the same data requires evidence that its initial world matches. A new attempt can generate new data.

The [background delivery example](../../examples/delayed-delivery.toml) exercises named participants, generated order data, a scheduled job and an explicit time advance. The [adapter matrix](../adapter-evidence.md) documents observable boundaries for framework and HTTP targets. Teams can supply [named deterministic checks](../registered-checks.md) on the verifier, including checks that can be reevaluated after teardown. Project membership and OIDC identity provisioning are described in the [deployment guide](../../deploy/README.md#team-access-and-sources).

The [acceptance guide](acceptance.md) maps these behaviors to the executable controls and the installation browser check.
