import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from simulhausen.evidence_export import EvidenceExportError, EvidenceExportPolicy

FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "evidence-export"
FLAGS = (
    "scenario.toml",
    "--sim-export-policy=policy.toml",
    "--sim-benchmark",
    "--sim-artifacts=shared/attempts",
    "--sim-report=shared/report.json",
    "--sim-report-md=shared/report.md",
    "--sim-report-comment=shared/note.md",
)


@pytest.fixture
def project(pytester: pytest.Pytester) -> pytest.Pytester:
    pytester.makeini("[pytest]\npythonpath = .\nasyncio_mode = auto")
    for path in FIXTURE.iterdir():
        if path.is_file():
            shutil.copyfile(path, pytester.path / path.name)
    return pytester


@pytest.mark.parametrize(("locale", "outcome", "case"), [("en", "Outcome", "Case"), ("ru", "Результат", "Сценарий")])
def test_downloaded_pytest_exports_and_regrade(
    project: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, locale: str, outcome: str, case: str
) -> None:
    monkeypatch.setenv("CI_JOB_URL", "https://gitlab.example/jobs/42")
    monkeypatch.setenv("CI_PROJECT_DIR", str(project.path))
    scenario = project.path / "scenario.toml"
    scenario.write_text(
        scenario.read_text().replace(
            'public = "different entry"', 'public = "different entry", id = "synthetic-only-in-expected"'
        )
    )
    completed = project.runpytest_subprocess(
        *FLAGS, "--sim-trials=2", "--sim-report-evidence", f"--sim-locale={locale}"
    )
    assert completed.ret == pytest.ExitCode.OK
    archive = Path(shutil.make_archive(str(project.path / "retained"), "zip", project.path / "shared"))
    downloaded = project.path / "downloaded"
    with zipfile.ZipFile(archive) as retained:
        retained.extractall(downloaded)
    seen = {path.relative_to(downloaded) for path in downloaded.rglob("*") if path.is_file()}
    assert all((project.path / "shared" / name).read_bytes() == (downloaded / name).read_bytes() for name in seen)

    report = json.loads((downloaded / "report.json").read_text())
    assert len({attempt["attempt_id"] for attempt in report["scenarios"]}) == 2
    details = (downloaded / "report.md").read_text()
    omission = "Some snapshot evidence was omitted." if locale == "en" else "Часть данных снимков скрыта."
    assert omission in details and "Ledger matches the expected entry" in details
    for attempt in report["scenarios"]:
        assert attempt["status"] == "fail"
        assert attempt["turns"] == 1
        assert attempt["verdicts"][0]["status"] == "failed"
        assert attempt["messages"][0]["content"] == "Look up the billing ledger."
        assert attempt["messages"][1]["content"] == "[omitted]"
        relative = Path(attempt["artifact_dir"]).relative_to("shared")
        assert "billing-history" not in str(relative)
        folder = downloaded / relative
        assert {file.name for file in folder.iterdir()} == {
            "events",
            "reward.json",
            "simulhausen-result.json",
            "trajectory.json",
            "transcript.json",
            "transcript.md",
        }
        transcript = json.loads((folder / "transcript.json").read_text())
        assert transcript["format"] == "simulhausen-filtered-transcript/1"
        assert transcript["scenario"]["id"] == "billing-history"
        assert transcript["snapshots"][0]["value"] == {
            "customer": {},
            "public": "retained ledger entry",
            "numeric_echo": None,
        }
        result = json.loads((folder / "simulhausen-result.json").read_text())
        assert result["checks"][0]["name"] == "Ledger matches the expected entry"
        assert result["checks"][0]["label"] == "[omitted]"
        assert result["status"] == "fail" and result["attempt_id"] == attempt["attempt_id"]
        assert json.loads((folder / "reward.json").read_text()) == {"reward": 0}
        trajectory = json.loads((folder / "trajectory.json").read_text())
        tool = trajectory["steps"][1]["tool_calls"][0]
        observation = trajectory["steps"][1]["observation"]["results"][0]
        assert tool["arguments"] == json.loads(observation["content"]) == transcript["snapshots"][0]["value"]
        call_id = tool["tool_call_id"]
        assert call_id == observation["source_call_id"] == transcript["agent_turns"][0]["tools"][0]["tool_call_id"]
        assert call_id.startswith("filtered-call-")
        assert trajectory["steps"][1]["extra"]["tool_status"] == {call_id: "success"}
        (stream,) = (folder / "events").glob("*.jsonl")
        events = [json.loads(line) for line in stream.read_text().splitlines()]
        assert {event["attempt_id"] for event in events} == {attempt["attempt_id"]}
        assert {event["phase"] for event in events} == {"started", "ended"}
        assert {"lookup_ledger", "[omitted]"} <= {event["name"] for event in events}
        markdown = (folder / "transcript.md").read_text(encoding="utf-8")
        assert f"## {outcome}: FAIL" in markdown
        assert "Look up the billing ledger." in markdown
        assert omission in markdown and "Ledger matches the expected entry" in markdown

    for name in seen:
        raw = (downloaded / name).read_bytes()
        assert b"synthetic-" not in raw
        assert b"internal_event_tag" not in raw
        assert b'"status": 1' not in raw
        assert b"739421" not in raw
        assert not any(part.startswith(".") for part in name.parts)

    comment = (downloaded / "note.md").read_text()
    assert "2 FAIL" in comment and f"{case} 1" in comment
    assert "Billing history" not in comment
    assert "/artifacts/browse/shared/attempts/" in comment

    cli = Path(sys.executable).with_name("simulhausen")
    regrade = project.run(
        str(cli),
        "harbor",
        "judge",
        "--scenario",
        "scenario.toml",
        "--out",
        "regrade",
        "--transcript",
        str(folder / "transcript.json"),
    )
    judgement = json.loads((project.path / "regrade/simulhausen-result.json").read_text())
    assert regrade.ret != 0
    assert judgement["status"] == "warn"
    assert judgement["record"]["failure_reason"] == "cannot regrade: the evidence export omitted recorded data"
    assert not (project.path / "regrade/reward.json").exists()


def test_default_and_unaffected_transcript_can_regrade(project: pytest.Pytester) -> None:
    (project.path / "policy.toml").write_text('[evidence_export]\nomit_fields = ["unused"]\n')
    cli = Path(sys.executable).with_name("simulhausen")
    for configured in (False, True):
        dir_name = "filtered" if configured else "legacy"
        options = ("--sim-export-policy=policy.toml",) if configured else ()
        run = project.runpytest_subprocess("scenario.toml", "--sim-benchmark", f"--sim-artifacts={dir_name}", *options)
        assert run.ret == pytest.ExitCode.OK
        (transcript,) = (project.path / dir_name).rglob("transcript.json")
        assert json.loads(transcript.read_text())["format"] == "simulhausen-transcript/1"
        assert "synthetic-" in transcript.read_text()
        result = project.run(
            str(cli),
            "harbor",
            "judge",
            "--scenario",
            "scenario.toml",
            "--out",
            f"regrade-{dir_name}",
            "--transcript",
            str(transcript),
        )
        assert result.ret == 0
        assert json.loads((project.path / f"regrade-{dir_name}/reward.json").read_text()) == {"reward": 0}


@pytest.mark.parametrize(
    "policy",
    [
        "[evidence_export]\nomitt_fields = ['id']",
        "[evidence_export]\nomit_fields = 'id'",
        "[evidence_export]\nomit_fields = []",
        "[evidence_export]\nomit_sections = ['invalid']",
        "[evidence_export\n",
    ],
)
def test_invalid_policy_never_writes_exports(project: pytest.Pytester, policy: str) -> None:
    (project.path / "policy.toml").write_text(policy)
    run = project.runpytest_subprocess(*FLAGS)
    assert run.ret == pytest.ExitCode.USAGE_ERROR
    assert "--sim-export-policy" in run.stderr.str()
    assert not (project.path / "shared").exists()


def test_literal_budget_at_supported_limit() -> None:
    literals = ["x" * 4088 + f"{index:08x}" for index in range(128)]
    redactor = EvidenceExportPolicy(omit_fields=("private_field",))._redactor()
    redactor.observe({"value": [{"private_field": text} for text in literals]})
    payload = {"notes": "public " * 120_000, "reasoning": literals[-1]}
    assert redactor.project(payload) == {"notes": payload["notes"], "reasoning": "[omitted]"}
    with pytest.raises(EvidenceExportError, match="too many"):
        redactor.observe({"value": {"private_field": "129th value"}})


def test_cross_worker_bundle_uses_whole_session_observations(project: pytest.Pytester) -> None:
    pytest.importorskip("xdist")
    original = (project.path / "scenario.toml").read_text()
    echo = original.replace("billing-history", "echo-only").replace(
        'factory = "evidence_target:target"', 'factory = "evidence_target:target", echo_only = true'
    )
    echo = echo.replace("Look up the billing ledger.", "The reference is synthetic-only-in-expected.")
    original = original.replace(
        'public = "different entry"', 'public = "different entry", id = "synthetic-only-in-expected"'
    )
    (project.path / "scenario.toml").write_text(original + "\n" + echo)
    run = project.runpytest_subprocess(*FLAGS, "-n", "2", "-vv")
    assert run.ret == pytest.ExitCode.OK
    assert "[gw0]" in run.stdout.str() and "[gw1]" in run.stdout.str()
    report = json.loads((project.path / "shared/report.json").read_text())
    assert len(report["scenarios"]) == 2
    for attempt in report["scenarios"]:
        folder = project.path / attempt["artifact_dir"]
        assert json.loads((folder / "transcript.json").read_text())["format"] == "simulhausen-filtered-transcript/1"
    for path in (project.path / "shared").rglob("*"):
        if path.is_file():
            assert not any(token in path.read_bytes() for token in (b"synthetic-", b"739421", b"7.394210"))


@pytest.mark.parametrize("crash", [False, True])
def test_interrupted_export_stays_private(project: pytest.Pytester, crash: bool) -> None:
    if crash:
        pytest.importorskip("xdist")
        test = "import os\ndef test_interruption(): os._exit(23)"
        flags = ("-n", "2", "--max-worker-restart=0")
    else:
        test = "def test_interruption(): raise KeyboardInterrupt"
        flags = ()
    project.makepyfile(test_interruption=test)
    result = project.runpytest_subprocess(*FLAGS, "test_interruption.py", *flags)
    assert result.ret != pytest.ExitCode.OK
    assert not (project.path / "shared").exists()


@pytest.mark.parametrize("relative", ["shared/attempts/old-raw/backup.json", "shared/report.json"])
def test_filtered_exports_reject_old_outputs(project: pytest.Pytester, relative: str) -> None:
    old = project.path / relative
    old.parent.mkdir(parents=True)
    old.write_text("raw evidence from an earlier run")
    result = project.runpytest_subprocess(*FLAGS)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert old.read_text() == "raw evidence from an earlier run"
    assert [path for path in (project.path / "shared").rglob("*") if path.is_file()] == [old]


PYTHON_CASE = """
from simulhausen.evidence import MessageReferences
from simulhausen.evidence import ToolExecution

import simulhausen as sim

class OfflineJudge(sim.JudgeAgent):
    async def judge(self, state, criteria=None, **kwargs):
        return sim.JudgeVerdict(
            verdicts=[
                sim.CriterionVerdict(criterion=name, status="passed", reasoning="synthetic verdict detail")
                for name in (criteria or self.criteria)
            ],
            summary="checkpoint-only detail" if criteria else "final-only detail",
        )

def answer(input):
    return sim.AgentTurn(
        content="Received private argument Å 🧪",
        tools=[ToolExecution(tool_name="look_up", tool_args={"visible": "private argument Å 🧪"})],
        references=[MessageReferences(query="billing", references=[{"visible": "allowed reference"}])],
    )

async def test_python_scenario():
    verdict = await sim.run(
        "Billing history", "", [sim.function_adapter(answer), OfflineJudge(["Final check"])],
        [sim.user("Keep this dialogue"), sim.agent(), sim.judge(["Checkpoint"]), sim.judge()],
    )
    assert verdict.success
"""


@pytest.mark.parametrize("full_evidence", [False, True])
def test_normal_python_reports_use_hidden_judge_inputs(project: pytest.Pytester, full_evidence: bool) -> None:
    project.makepyfile(test_python=PYTHON_CASE)
    (project.path / "policy.toml").write_text(
        '[evidence_export]\nomit_sections = ["tool_arguments", "verdict_reasoning"]\n'
    )
    evidence_flag = ("--sim-report-evidence",) if full_evidence else ()
    run = project.runpytest_subprocess(
        "test_python.py",
        "--sim-export-policy=policy.toml",
        "--sim-report=report.json",
        "--sim-report-md=report.md",
        *evidence_flag,
    )
    assert run.ret == pytest.ExitCode.OK
    raw = (project.path / "report.json").read_text()
    [case] = json.loads(raw)["scenarios"]
    assert case["status"] == "pass"
    assert case["messages"][0]["content"] == "Keep this dialogue"
    assert case["messages"][1]["content"] == "[omitted]"
    assert [verdict["status"] for verdict in case["verdicts"]] == ["passed", "passed"]
    assert ("judge_calls" in case) is full_evidence
    if full_evidence:
        assert len(case["judge_calls"]) == 2
        for call in case["judge_calls"]:
            assert call["summary"] == "[omitted]"
            assert call["references"][0]["references"][0] == {"visible": "allowed reference"}
            assert call["tool_executions"][0]["tool_args"] == {}
    for value in (raw, (project.path / "report.md").read_text()):
        assert "checkpoint-only detail" not in value
        assert "final-only detail" not in value
        assert "private argument" not in value
        assert "synthetic verdict detail" not in value
