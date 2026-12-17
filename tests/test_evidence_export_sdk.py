import json
from pathlib import Path

import pytest

from simulhausen import CriterionVerdict, EvidenceExportPolicy, JudgeCall, ScenarioResult
from simulhausen.evidence import ToolExecution
from simulhausen.harbor.evidence_export import export_attempt
from simulhausen.harbor.play import play_and_judge
from simulhausen.harbor.spec import load_scenarios
from simulhausen.reporting import ScenarioRecord, to_comment, to_json, to_markdown

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "evidence-export"


async def test_sdk_bundles_filter_the_supplied_attempt_without_mutating_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLE))
    [spec] = load_scenarios(EXAMPLE / "scenario.toml")
    assert spec.target is not None
    judgement = await play_and_judge(spec, spec.target)
    assert judgement.transcript is not None
    original = judgement.transcript.model_dump_json()

    out = tmp_path / "attempt"
    policy = EvidenceExportPolicy.load(EXAMPLE / "policy.toml")
    export_attempt(out, judgement, policy=policy, locale="ru")

    transcript = (out / "transcript.json").read_text()
    assert "retained ledger entry" in transcript
    assert "synthetic-" not in transcript
    assert json.loads(transcript)["format"] == "simulhausen-filtered-transcript/1"
    assert judgement.transcript.model_dump_json() == original
    assert "synthetic-" in original
    markdown = (out / "transcript.md").read_text(encoding="utf-8")
    assert "## Результат: FAIL" in markdown
    assert "synthetic-" not in markdown
    with pytest.raises(FileExistsError):
        export_attempt(out, judgement, policy=policy)
    assert (out / "transcript.json").read_text() == transcript


@pytest.mark.parametrize("field", ["trace", "metrics", "user_input_schema"])
def test_exports_filter_tool_metadata_before_matching_echoes(field: str) -> None:
    secret = "private@example.test"
    payload = {"email": secret, "public": "visible"}
    data = [payload] if field == "user_input_schema" else payload
    tool = {"tool_name": "lookup", field: data, "tool_args": {"arg": "hidden-argument"}}
    policy = EvidenceExportPolicy(omit_fields=("email",), omit_sections=("tool_arguments",))
    record = ScenarioRecord(
        test_id="case",
        result=ScenarioResult(
            name="case",
            description="",
            success=True,
            messages=[{"role": "assistant", "content": secret}],
            judge_calls=[JudgeCall.from_dict({"criteria": ["check"], "tool_executions": [tool]})],
        ),
    )
    encoded = to_json([record], evidence=True, export_policy=policy)
    assert secret not in encoded and "hidden-argument" not in encoded
    assert "visible" in encoded and "lookup" in encoded
    assert secret not in to_json([record], export_policy=policy)
    assert secret not in to_markdown([record], export_policy=policy)
    redactor = policy._redactor()
    transcript = {"agent_turns": [{"tools": [tool]}], "echo": secret}
    redactor.observe(transcript)
    assert secret not in json.dumps(redactor.project(transcript))


@pytest.mark.parametrize("key", ["tool_args", "arguments"])
def test_hidden_argument_echoes_in_filtered_dialogue(key: str) -> None:
    secret = "private@example.test"
    tool = {"tool_name": "lookup", key: {"customer": secret}}
    record = ScenarioRecord(
        test_id="case",
        result=ScenarioResult(
            name="case",
            description="",
            success=True,
            messages=[{"role": "assistant", "content": secret}],
            judge_calls=[JudgeCall.from_dict({"criteria": ["check"], "tool_executions": [tool]})],
        ),
    )
    policy = EvidenceExportPolicy(omit_sections=("tool_arguments",))
    assert secret not in to_json([record], evidence=True, export_policy=policy)
    assert secret not in to_markdown([record], export_policy=policy)


def test_sdk_reports_use_structured_data_in_the_supplied_records() -> None:
    secret = "sample account Å 🧪"
    present = ScenarioRecord(
        test_id=f"test_account.py::test_account[{secret}]",
        result=ScenarioResult(
            name=f"Check {secret}",
            description="Check the billing ledger",
            success=False,
            attempt_id="997b64f1-37f8-4451-bfb1-ce461dca663e",
            artifact_dir="private/raw",
            verdicts=[CriterionVerdict(criterion="Account is listed", status="failed", reasoning=secret)],
            messages=[{"role": "user", "content": "Look up the billing ledger."}],
            judge_calls=[
                JudgeCall(
                    criteria=["Account is listed"],
                    tool_executions=[ToolExecution(tool_args={"id": secret, "query": "billing ledger"})],
                )
            ],
        ),
    )
    policy = EvidenceExportPolicy(omit_fields=("id",))
    encoded = to_json([present], evidence=True, export_policy=policy)
    [attempt] = json.loads(encoded)["scenarios"]
    assert attempt["judge_calls"][0]["tool_executions"][0]["tool_args"] == {"query": "billing ledger"}
    [verdict] = attempt["verdicts"]
    assert verdict["criterion"] == "Account is listed"
    assert verdict["status"] == "failed"
    assert verdict["reasoning"] == "[omitted]"
    assert secret not in to_json([present], export_policy=policy)
    assert secret in to_json([present], evidence=True)

    markdown = to_markdown([present], export_policy=policy)
    assert "Account is listed" in markdown and "billing ledger" in markdown
    assert secret not in markdown
    note = to_comment([present], export_policy=policy)
    assert "Case 1" in note and "1 FAIL" in note
    assert secret not in note and "private/raw" not in note


def test_configured_plugin_publishes_all_outputs_in_process(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLE))
    monkeypatch.setenv("CI_JOB_URL", "https://gitlab.example/jobs/42")
    monkeypatch.setenv("CI_PROJECT_DIR", str(pytester.path))
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function")
    scenario = pytester.path / "scenario.toml"
    scenario.write_bytes((EXAMPLE / scenario.name).read_bytes())
    policy = pytester.path / "evidence.toml"
    policy.write_bytes((EXAMPLE / "policy.toml").read_bytes())
    run = pytester.runpytest_inprocess(
        str(scenario),
        f"--sim-export-policy={policy}",
        "--sim-artifacts=shared/attempts",
        "--sim-report=shared/report.json",
        "--sim-report-md=shared/report.md",
        "--sim-report-comment=shared/note.md",
    )
    assert run.ret == pytest.ExitCode.TESTS_FAILED
    [attempt] = json.loads((pytester.path / "shared/report.json").read_text())["scenarios"]
    assert attempt["status"] == "fail"
    assert "synthetic-" not in (pytester.path / "shared/report.md").read_text()
    assert "/artifacts/browse/shared/attempts/" in (pytester.path / "shared/note.md").read_text()
    assert (pytester.path / attempt["artifact_dir"] / "transcript.json").exists()
