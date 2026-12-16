# Reviewing simulation failures in CI and the terminal

16 December 2026 · SDK revision `f4e2f74`

A reviewer needs to know which rule failed, which scenario triggered it and where to
inspect the attempt. A developer reading the end of a test run needs the same answers.
The most consequential ambiguity in the current report appears when almost every
attempt passes.

## A critical failure in a mostly successful run

I rendered ten synthetic cases using `_result` and `_records` from the
[reporting fixtures](../../tests/test_reporting.py).
The first case, `refund`, failed its single attempt. I marked it critical with a
`CaseRule` for `test_file.py::test_0`. The remaining nine cases, `ordinary-0` through
`ordinary-8`, passed once each. I used the remaining [policy defaults](../../src/simulhausen/policy.py)
and called the [three renderers](../../src/simulhausen/reporting.py) with the same records
and gate decision in English and Russian. No model or hosted CI job ran.

| Surface | Observed output in both languages |
| --- | --- |
| Full Markdown | The gate heading says FAIL because a critical case failed. The next visible heading shows a green 90% because nine of ten judged attempts passed. |
| Compact comment | FAIL comes first. Verification, 9/9 ordinary cases and attempt counts precede the critical failure. A matching authored snapshot diagnosis can already take precedence in other cases. |
| Terminal | The gate appears at the top. Case decisions and a seven-column table including dialogue follow. Captured `render_console` output alone took 85 lines at 80 columns and 62 at 120, excluding pytest's own output. |

These are renderer observations. They establish that the gate can scroll out of view
and that the two headings can give competing visual cues. They do not measure how
often a reviewer makes a mistake.

## What the developer actually sees

The [bot comment on PR 23](https://github.com/ormeilu/simulhausen/pull/23#issuecomment-7589396475)
reports one verified case and zero ordinary cases out of zero. It gives the thresholds
for those absent cases and a UUID, but never names the specific behavior tested.
The [GitHub workflow](../../.github/workflows/ci.yml) already updates one comment and
adds a download link. The [GitLab example](../../README.md#comparing-with-a-baseline)
creates a fresh note on each run.

I ran the [scripted refund scenario](../../examples/refund-once.toml) via pytest 9.1.1
in a temporary example directory with the [critical case rule](../../examples/refund-gate.toml).
For the negative control I enabled `allow_duplicate` in the target. I used the positive
control's JSON as the baseline for the one- and five-attempt failures. The counts
below include pytest output with `-q`, 80 columns, no color, and both report files enabled.

| Input | RU lines | EN lines | Last pytest count | Exit |
| --- | ---: | ---: | --- | ---: |
| One successful refund scenario | 53 | 53 | 1 passed | 0 |
| Same request refunded twice | 65 | 64 | 1 passed | 1 |
| Same failure across five trials | 248 | 243 | 1 passed | 1 |
| Duplicate refund without the suite policy | 65 | 64 | 1 failed | 1 |

The [session hook](../../src/simulhausen/pytest_plugin.py) changes the exit code
after the pytest item has completed. The final pytest count is accurate for items.
It says nothing about the gate. Without the gate, the same expected and observed
arrays appeared twice inside a single error. The [summary](../../src/simulhausen/reporting.py)
also counted the failed snapshot as a script/runtime error because it had a failure
reason and no harness error. Use the actual source of the verdict when categorizing it.

Three additional synthetic inputs expose different decisions. With nine passing cases
and a failed critical refund, the real pytest path also yielded a green 90% in the
full report. A fixture timeout yielded WARN on the attempt and FAIL on the gate,
with a misleading 0% on zero judged attempts. At a trial threshold of 80%, four
passes and one failure passed the gate. The compact comment counted the failure
but omitted its scenario because the case passed.

## What other tools expose

The following observations come from primary documentation. The limitations describe
where each pattern needs care in Simulhausen.

| Source | Documented behavior | Limit for simulations |
| --- | --- | --- |
| [GitLab unit test reports](https://docs.gitlab.com/ci/testing/unit_test_reports/) | The MR separates new failures, errors, existing failures and fixes. Without a usable baseline GitLab shows current failures. A test opens details. | A missing baseline cannot establish a regression. A JUnit report alone does not determine job status. |
| [Braintrust evaluation action](https://github.com/braintrustdata/eval-action) and [PR example](https://www.braintrust.dev/articles/llm-eval-pipeline-github-actions) | An updated comment links to the experiment and pairs averages with counts of improved and regressed cases. The action can post completed summaries and a log link on CLI error. | Averages can hide a critical failure. Matrix jobs sharing the same comment key can overwrite one another. |
| [Promptfoo CI example](https://www.promptfoo.dev/docs/integrations/ci-cd/) and [viewer](https://www.promptfoo.dev/docs/usage/web-ui/) | The sample PR message contains a pass rate and a results link. The viewer offers per-output grading details and an export of failed tests. | This is an example integration. A reviewer without viewer access cannot identify a failing case from that message alone. |
| [Publish Unit Test Results](https://github.com/EnricoMi/publish-unit-test-result-action) | The action updates an existing comment and links failures to a check summary. It can flag removed tests even if the total stays constant. | Detecting removals depends on annotation configuration. In Simulhausen the declared case inventory establishes which missing cases matter. |
| [pytest output](https://docs.pytest.org/en/stable/how-to/output.html) and [Playwright reporters](https://playwright.dev/docs/test-reporters) | pytest's `-r` selects outcomes for an end summary. Playwright can pair failure diagnostics in the terminal with a full HTML report. | A completed pytest item can contain a failed scenario. Independent simulation trials have different semantics from retries. |
| [LangWatch Scenario pytest plugin](https://scenario-docs.langwatch.ai/reference/python/scenario/pytest_plugin.html) | The documented example uses a vertical list with a scenario name, outcome, duration, reasoning and criteria. | A separate block per trial still grows linearly. Group independent trials by scenario before showing an example failure. |

## Proposed reading order

**Review comment.** Update a single note per suite and head revision stream. Identify
the tested commit so reviewers can spot stale results. A clean run needs one line with
scope, decision and report link. If an earlier run failed, update that comment with the
resolution. Keep the current outcome visible even without a baseline. With comparable
data, group by newly failing, still failing and fixed cases. Put a critical failure
first even when it predates the change. Fold multiple attempts and the baseline delta
into one entry per case. Surface mixed results that met the threshold, including the
failed attempt number. Keep the current five-case limit and link to the remainder.
Only show a threshold when it explains the decision.

Use the authored public diagnosis where available. With a filtered export, retain
anonymous identifiers and safe status labels. Never derive public copy from a raw
exception, a prompt or a transcript. Link to the failed attempt when possible. Label
an archive download as such. Otherwise fall back to the job and a safe identifier.
Keep the comment readable as plain Markdown without relying on color or HTML.

**Terminal.** Keep pytest's own failures. End with the affected node, expected and
observed values, a scoped rerun when valid, the actual artifact path if written, and
the suite decision with the process status. Keep passing cases, tool lists and dialogue
out of the default summary. Preserve detailed diagnostics on demand. A selected
rerun checks the behavior only. Applying a full inventory gate to a subset can fail
on omitted cases. A benchmark can observe failures without blocking the job.

I tested the ordering with an external `pytest_sessionfinish` wrapper running after
the inner hooks on pytest 9.1.1. The final line followed pytest's count in all three
probes. Gate FAIL with passing items exited 1, gate PASS alone exited 0, and gate
PASS with an unrelated failed assertion exited 1. In that last case lead with the
pytest failure. Verify other pytest versions, xdist and disabled terminal output
before adopting the hook.

**Detailed report.** Open at the first failure. Show the first unexpected state
transition and the expected and observed values together. Put the transcript, exact
assertion, attempt ID and successful checks one level deeper. Keep target reply
medians, sample counts and absolute change together. Two sub-millisecond replies
from the local fixture cannot establish a performance trend. Keep timing observational.
When no attempt was judged, show an unavailable rate and explain what prevented
verification. Keep machine-readable data and policy decisions unchanged.

## Design hypotheses to test

- **Give the gate the only status color.** Show the critical case and its policy reason
  immediately under the decision. Keep attempt counts neutral. Show unverified attempts
  separately and distinguish a pytest error from the [suite decision](../../README.md#enforcing-a-release-policy).
- **Keep the comment useful if its links expire.** Include a safe case identifier,
  attempt reference when available, and a link to the relevant artifact or job.
  Keep dialogue and raw state in access-controlled artifacts. Preserve anonymous export
  behavior. When the [comparison basis](../../README.md#comparing-with-a-baseline)
  changed or is unknown, describe the observed decline and leave its cause open.
- **End the terminal report with the decision and the affected cases.** Offer dialogue,
  successful trials and detailed timings on demand. Retain the complete record in the
  configured artifacts.

Compare the current and proposed outputs in both locales. Give reviewers the critical
refund fixture, an unavailable judge and a run without a baseline. Ask them to identify
the decision, explain the cause supported by the evidence and locate the relevant
attempt. Record wrong answers and time to the first correct explanation, including
when the artifact is unavailable.

## Verification after the redesign

I repeated the scripted refund runs above in the same pytest environment, with
80 columns, `-q`, no color and the same artifact options. Counts include pytest's
own output and any captured setup messages. The process exit codes were unchanged.

| Input | RU lines before → after | EN lines before → after | Exit |
| --- | ---: | ---: | ---: |
| One successful refund scenario | 53 → 4 | 53 → 4 | 0 |
| Same request refunded twice | 65 → 12 | 64 → 12 | 1 |
| Same failure across five trials | 248 → 13 | 243 → 13 | 1 |
| Duplicate refund without the suite policy | 65 → 19 | 64 → 19 | 1 |

With the gate enabled, pytest still reported one passing item in the duplicate
refund runs. The terminal then showed the duplicate, one expected record and two
observed records, the rerun command, the report path and the failing gate with
exit code 1. A separate unit test failure alongside a passing gate led with the
pytest failure in all three outputs.

I checked Markdown locally with Pandoc's GFM reader and Chromium at 375 and 930
pixels. A scripted FAQ example changed a ten-day deadline to three days. The two
numbers were emphasized in the comparison, and the authored reference was in
its own disclosure. [Answer-card tests](../../tests/test_answer_cards.py) cover
missing and changed comparison data, filtering and byte limits. Hosted rendering
and reviewer task completion times remain unmeasured.
