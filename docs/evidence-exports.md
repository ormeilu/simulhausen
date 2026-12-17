# Filter evidence exports

Keep an export policy in the project that runs pytest. Optionally add
`--sim-export-policy=ci/evidence.toml` to that project's pytest `addopts`. The same
policy works for Python scenarios, declarative files and offline published-suite CI.

```toml
[evidence_export]
omit_fields = ["customer_id", "name", "email"]
omit_sections = ["tool_arguments", "verdict_reasoning"]
```

Set at least one field or section. Both settings take arrays.

| Setting | What the export omits |
| --- | --- |
| `omit_fields` | Exact, case-sensitive JSON member names at any depth inside captured application data. This includes snapshots, generated inputs, condition values, target options, tool arguments, results and provider metadata, references and structured event metadata. A field such as `name`, `id` or `status` can be removed from a payload while the corresponding report or event field keeps its protocol meaning. |
| `dialogue` | Message bodies, including bodies in the trajectory and Markdown. Roles, turns and message order stay visible. |
| `tool_arguments` | The argument payload of each tool call. Tool names, execution status and allowed results stay visible. |
| `verdict_reasoning` | Reasoning from scenario outcomes, checks, judge scores and verdicts, including intermediate judge call summaries. Criteria and verdict status stay visible when their text is allowed. |

The filter also uses the selected scalar values to omit free-form strings that
echo them. For example, a snapshot check can include a JSON copy of its
observation in its label, and an agent can repeat the same value in dialogue.
A matching string is replaced by `[omitted]` before Markdown formatting.
Matching numbers in application data become JSON `null`. Equivalent decimal
spellings such as `48`, `48.0` and `4.8e1` match the same selected number.
Escaped quotes, Unicode and up to two layers of ordinary JSON or Python string
escapes are handled. Provider-assigned tool call IDs that echo omitted values
get opaque replacements. Simulator-owned correlation IDs, counts, status
codes and other protocol fields retain their meaning.

The policy covers declared fields and literal echoes of values present in
the exported pytest session. It cannot infer secrets from paraphrases,
partial copies, arbitrary encodings or unobserved values. Keep private data
out of input filenames and the CI job and artifact paths.

## Archive the filtered outputs

With a policy, pytest filters these outputs:

- `--sim-report` with or without `--sim-report-evidence`.
- `--sim-report-md` and `--sim-report-comment`. The compact note uses numbered
  cases and status counts. It can link to the current job and filtered attempt
  directories on GitLab. An export policy disables FAQ answer cards and author
  references in both Markdown outputs, including with `--sim-report-comment-answers`.
  The detailed report still includes dialogue unless the policy omits it.
- The simulation summary in the terminal uses anonymous counts and statuses,
  even with `-v`. Other pytest output and application logs can contain private data.
- `--sim-artifacts` for declarative attempts. Each completed bundle can contain
  a transcript, trajectory, combined Markdown, result, reward and event
  streams. Pytest inspects the full session across xdist workers before
  publishing any bundles. The attempt directories have opaque names.

Use a fresh CI job directory. Configured report files must have new paths, and
the attempt root must be new or empty. Pytest rejects reused destinations and
leaves existing files intact. Upload only the requested outputs after export
completes. When requesting JSON alongside other outputs, use the presence of
the new JSON report to check completion. A product FAIL or failing gate can
still produce a complete export. Interrupted sessions or failed worker
processes leave the requested outputs unpublished. Downloads contain the
same files that CI archived.

Keep the release manifest, test declarations, pytest stdout and logs,
response cache, raw Harbor outputs and explicit `--sim-events` live capture
in private storage. Managed runner and admin capture and downloads continue
to follow their own access controls. Putting these inputs or captures
beside filtered files does not filter them. With no export policy, existing
SDK and pytest output keeps its original contents and timing.

The policy file may contain up to 32 field names of up to 64 ASCII characters
each. A session supports up to 128 distinct selected scalar values, text
values up to 4,096 characters and finite numbers written in up to 128
characters. Payload inspection is limited to 8 MiB of text, 100,000 nodes
and 64 levels per document. Pytest limits staged attempt inputs to 32 MiB
per session and divides that budget among xdist workers. Each attempt can capture up to
eight event streams of 1 MiB each. Exceeding a limit stops the export.

## Regrade or use the Python API

A transcript whose evidence changed uses the
`simulhausen-filtered-transcript/1` format. Running
`simulhausen harbor judge` with that transcript reports WARN and explains that
the export omitted recorded data. Regrading exits without using placeholder
evidence. Historical transcripts and exports whose transcript evidence did
not change keep the original format and grade normally. Local regrade output
also uses the declaration you supplied. Keep it private unless you export it
under the project policy.

In Python, construct `simulhausen.EvidenceExportPolicy` or load a TOML file
with `EvidenceExportPolicy.load(path)`. Pass it as `export_policy` to
`simulhausen.reporting.to_json`, `to_markdown` or `to_comment`. The full report
functions discover values in their supplied scenario records. For declarative
snapshots and tool evidence, use configured pytest or call
`simulhausen.harbor.evidence_export.export_attempt(out_dir, judgement, policy=policy)`.
That SDK call projects the one supplied attempt. The original judgement is
available to private code.

## Run the offline control

Run this from the repository root with fresh output paths:

```sh
uv run pytest -c examples/pytest.ini -o pythonpath=evidence-export \
  examples/evidence-export/scenario.toml --sim-benchmark --sim-trials=2 \
  --sim-export-policy=examples/evidence-export/policy.toml \
  --sim-artifacts=shared/attempts --sim-report=shared/report.json \
  --sim-report-md=shared/report.md --sim-report-comment=shared/note.md
```

The example intentionally fails a ledger check and records both attempts.
The test below archives and reopens those outputs, then regrades a
downloaded transcript. It needs no model or external service.

```sh
uv run pytest tests/test_evidence_export.py::test_downloaded_pytest_exports_and_regrade --no-cov
```
