# Scenario testing

Teams use scenarios to exercise agents, observe their effects on a test world and decide whether the results meet their release policy.

## Authoring

**Scenario**: A named case describing participants, initial conditions, actions and criteria for an agent interaction or job.

**Scenario source**: The place that owns an independently editable copy of a scenario. Related copies can have the same scenario identity and different publication histories.

**Scenario revision**: A particular version of a scenario in one source.

**Suite**: An explicitly selected collection of scenarios to assess together.

**Target**: The agent, workflow or multi-agent system whose behavior a scenario exercises.
_Avoid_: Agent, when the simulator or judge could also be meant.

**Simulated user**: A participant with a goal, knowledge and communication channels that represents a user of the target.

**Test world**: The people, data, services, time and pending work represented within an attempt.

**Test environment**: The setting in which the target and its dependencies are available to a run.
_Avoid_: Stand.

## Execution and evidence

**Run**: One execution of a selection of scenario revisions under a particular policy.

**Attempt**: One execution of one scenario revision against a target, starting from a specified initial world.
_Avoid_: Run, when counting repetitions of one scenario.

**World snapshot**: A record of selected test-world state at a particular point in an attempt. Its scope determines which questions it can answer.

**Evidence**: The observations available to assess a criterion, including messages, observed calls, results and world snapshots.

**Event stream** records the start and end of observed operations from one execution process. A Harbor attempt can have a stream from the target and a separate stream from its verifier. Both refer to the same attempt.

**Call outcome** records whether an observed operation completed, raised an error or was cancelled. A database check can complete successfully and deliver a failing verdict.

**Criterion**: A named expectation about behavior or an outcome at a specified point in a scenario.

**Verdict**: An assessment of a single criterion from the available evidence. A judge or a deterministic check can produce one.

**Regrade**: A new assessment of existing evidence from an attempt.
_Avoid_: Rerun.

## Release decisions

**Critical scenario**: A scenario whose first observed product failure blocks the run's release decision.

**Ordinary scenario**: A scenario whose result contributes one vote toward the suite's configured thresholds.

**Unverified scenario**: A scenario for which the required assessment could not be made from the available attempts and evidence.

**Attempt pass rate**: The share of passed attempts among the judged attempts of one scenario.

**Verification coverage**: The share of selected scenarios for which the run obtained the required assessment.
_Avoid_: Pass rate, coverage without a denominator.

**Gate decision**: The release policy's outcome for a run, together with the rule and results that produced it.
_Avoid_: Judge verdict.


## Test infrastructure

**Environment registration**: The developer-owned configuration that resolves the names a scenario can use to reach its target, world and tools. Each run records the selected environment.

**Runner**: The process that claims assignments for one environment, executes them and delivers evidence. It keeps a local spool while the admin application is unreachable.

**Job**: In the admin queue, one assignment to execute, repeat or regrade a scenario. Inside a scenario, a background job is work submitted to the system under test.

**Human review**: A person's expected verdict and explanation about a criterion in a saved attempt. It stays alongside the original verdict and can serve as a reference when assessing a new judge.
