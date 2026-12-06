import hashlib
import json
from typing import Any
from uuid import UUID

import pytest

from simulhausen.ci_suites import PublishedSuite

SUITE, RELEASE, ADMIN, GIT, REV_A, REV_B = [str(UUID(int=n)) for n in range(1, 7)]
FLAGS = ["--sim-suite=bundle.json", "--sim-registry=registry.toml", "--sim-environment=local", "--sim-report=out.json"]

REGISTRY = """
[environments.local.targets.primary]
type = "python"
factory = "shop:target"
world_factory = "shop:world"
"""

SHOP = """
import simulhausen as sim
from simulhausen.world import WorldRegistry


def target():
    return sim.function_adapter(lambda turn: "order refunded")


def world():
    return WorldRegistry(observations={"ledger": lambda: 1}, participants={"auditor": target()})
"""


def _snapshot(source: str, record: str, revision: str) -> dict[str, Any]:
    spec = {
        "id": "refund",
        "name": "Same display name",
        "description": "Check the refund",
        "target": {"type": "registered", "name": "primary"},
        "participants": {"reviewer": {"type": "target", "registration": "auditor"}},
        "script": [
            {"user": "refund me"},
            {"agent": True},
            {"send": {"sender": "user", "recipient": "reviewer", "content": "check the ledger"}},
            {"reply": {"sender": "reviewer", "recipient": "user"}},
            {"capture": {"reader": "ledger", "name": "ledger-after"}},
        ],
        "checks": [{"type": "snapshot_equals", "snapshot": "ledger-after", "expected": 1 if source == "git" else 2}],
    }
    # A Git file may contain several declarations but only the frozen member is scheduled.
    other = {**spec, "id": "unselected", "target": {"type": "registered", "name": "not-installed"}}
    text = json.dumps({"scenarios": [spec, other]}, ensure_ascii=False) + "\r\n"
    return {
        "scenario": record,
        "scenario_id": "refund",
        "format": "json",
        "scenario_text": text,
        "source": source,
        "revision": revision,
        "name": "UI label",
        "scenario_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


@pytest.fixture
def bundle(pytester: pytest.Pytester) -> pytest.Pytester:
    pytester.makeini("[pytest]\npythonpath = .")
    pytester.makepyfile(shop=SHOP)
    pytester.makefile(".toml", registry=REGISTRY)
    data = {
        "version": 1,
        "suite": SUITE,
        "release": RELEASE,
        "name": "Billing",
        "policy": {
            "attempts": 2,
            "min_verification": 0.1,
            "fail_below": 0.4,
            "warn_below": 0.9,
            "scenario": [{"scenario_id": "refund", "attempts": 3}, {"case_id": GIT, "critical": True}],
        },
        "scenarios": [_snapshot("git", GIT, REV_A), _snapshot("admin", ADMIN, REV_B)],
    }
    (pytester.path / "bundle.json").write_text(json.dumps(data))
    return pytester


@pytest.mark.parametrize("parallel", [False, True])
def test_published_members_use_pinned_source_policy_registry_and_trials(
    bundle: pytest.Pytester, parallel: bool
) -> None:
    if parallel:
        pytest.importorskip("xdist")
    bundle.makepyfile(test_unrelated="def test_should_not_be_discovered(): assert False")
    run = bundle.runpytest_subprocess(*FLAGS, *(["-n", "2"] if parallel else []))
    assert run.ret == pytest.ExitCode.TESTS_FAILED  # The only verified ordinary case failed.
    run.assert_outcomes(passed=2)
    report = json.loads((bundle.path / "out.json").read_text())
    gate = report["gate"]
    assert (gate["status"], gate["total"], gate["verified"], gate["ordinary_verified"]) == ("fail", 2, 2, 1)
    assert {(c["critical"], c["passed"], c["failed"]) for c in gate["cases"]} == {(True, 2, 0), (False, 0, 3)}
    assert len(report["scenarios"]) == 5
    assert all(attempt["provenance"]["criteria"] for attempt in report["scenarios"])
    source = report["published_suite"]
    assert (
        source["release"] == RELEASE
        and source["manifest_sha256"] == hashlib.sha256((bundle.path / "bundle.json").read_bytes()).hexdigest()
    )
    assert {c["revision"] for c in source["cases"]} == {REV_A, REV_B}
    assert [c["target"]["name"] for c in source["cases"]] == ["primary"] * 2
    assert {c["test_id"] for c in source["cases"]} == {s["test_id"] for s in report["scenarios"]}


def test_published_selection_gaps_and_independent_pytest_failure(bundle: pytest.Pytester) -> None:
    path = bundle.path / "bundle.json"
    data = json.loads(path.read_text())
    data["policy"]["fail_below"] = 0
    data["policy"]["warn_below"] = 0
    path.write_text(json.dumps(data))
    result = bundle.runpytest_subprocess(*FLAGS, "-k", GIT)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    gate = json.loads((bundle.path / "out.json").read_text())["gate"]
    assert gate["reasons"][0].startswith("Incomplete pinned verification")
    assert [c["missing"] for c in gate["cases"] if not c["verified"]] == [3]
    bundle.makepyfile(test_unit="def test_database_schema(): assert False")
    result = bundle.runpytest_subprocess(*FLAGS, "test_unit.py")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(failed=1, passed=2)
    gate = json.loads((bundle.path / "out.json").read_text())["gate"]
    assert (gate["status"], gate["pytest_exit_code_before_gate"]) == ("pass", 1)


def test_missing_release_is_reported_as_unverified_before_execution(bundle: pytest.Pytester) -> None:
    (bundle.path / "bundle.json").unlink()
    bundle.makepyfile(test_unrelated="raise AssertionError('the fallback suite ran')")
    result = bundle.runpytest_subprocess(*FLAGS, "--sim-report-comment=comment.md")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*Required suite release unavailable (unverified)*"])
    report = json.loads((bundle.path / "out.json").read_text())
    assert report["gate"]["status"] == "fail"
    assert report["gate"]["reasons"] == ["Required suite release unavailable (unverified)"]
    assert report["gate"]["verified"] == 0
    assert report["scenarios"] == []
    assert "Required suite release unavailable (unverified)" in (bundle.path / "comment.md").read_text()


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("checksum", "SHA-256 mismatch"),
        ("selector", "no scenario with id"),
        ("duplicate", "duplicate source record"),
        ("dangling-rule", "unknown or mismatched case_id"),
        ("target", "must be exactly"),
        ("extra-target-key", "must be exactly"),
        ("participant-factory", "factory"),
        ("wrong-version", "version"),
        ("draft", "revision"),
    ],
)
def test_invalid_release_fails_before_execution(bundle: pytest.Pytester, mutation: str, message: str) -> None:
    path = bundle.path / "bundle.json"
    manifest = json.loads(path.read_text())
    snap = manifest["scenarios"][0]
    if mutation == "checksum":
        snap["scenario_text"] += "\n"
    elif mutation == "selector":
        snap["scenario_id"] = "missing"
    elif mutation == "duplicate":
        manifest["scenarios"].append(snap)
    elif mutation == "dangling-rule":
        del manifest["scenarios"][0]
    elif mutation in ("target", "extra-target-key", "participant-factory"):
        doc = json.loads(snap["scenario_text"])
        target = doc["scenarios"][0]["target"]
        if mutation == "participant-factory":
            doc["scenarios"][0]["participants"]["reviewer"]["factory"] = "untrusted:factory"
        else:
            target["world_factory"] = "untrusted:factory"
        if mutation == "target":
            target["type"] = "python"
        snap["scenario_text"] = json.dumps(doc)
        snap["scenario_sha256"] = hashlib.sha256(snap["scenario_text"].encode()).hexdigest()
    elif mutation == "wrong-version":
        manifest["version"] = 2
    elif mutation == "draft":
        snap["revision"] = "draft:test:1"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match=message):
        PublishedSuite.load(path, bundle.path / "registry.toml", "local")


def test_empty_php_policy_and_legacy_release_version(bundle: pytest.Pytester) -> None:
    path = bundle.path / "bundle.json"
    manifest = json.loads(path.read_text())
    manifest["policy"] = []
    path.write_text(json.dumps(manifest))
    assert [case.attempts for case in PublishedSuite.load(path, bundle.path / "registry.toml", "local").cases] == [1, 1]


@pytest.mark.parametrize("option", ["--sim-trials=1", "--sim-gate=other.toml", "--sim-benchmark"])
def test_conflicting_release_overrides_are_usage_errors(bundle: pytest.Pytester, option: str) -> None:
    result = bundle.runpytest_subprocess(*FLAGS, option)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert "--sim-suite pins" in result.stderr.str()


def test_offline_release_note_matches_sources_and_marks_changed_criteria(
    bundle: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = bundle.runpytest_subprocess(*FLAGS)
    assert baseline.ret == pytest.ExitCode.TESTS_FAILED
    (bundle.path / "out.json").rename(bundle.path / "baseline.json")

    path = bundle.path / "bundle.json"
    manifest = json.loads(path.read_text())
    manifest["release"] = str(UUID(int=20))
    for snapshot in manifest["scenarios"]:
        doc = json.loads(snapshot["scenario_text"])
        check = doc["scenarios"][0]["checks"][0]
        check["expected"] = 3 - check["expected"]
        snapshot["scenario_text"] = json.dumps(doc)
        snapshot["scenario_sha256"] = hashlib.sha256(snapshot["scenario_text"].encode()).hexdigest()
        snapshot["revision"] = str(UUID(int=21 if snapshot["source"] == "git" else 22))
    path.write_text(json.dumps(manifest))

    job_url = "https://gitlab.example.test/team/shop/-/jobs/432"
    monkeypatch.setenv("CI_JOB_URL", job_url)
    monkeypatch.setenv("CI_PROJECT_DIR", str(bundle.path))
    current = bundle.runpytest_subprocess(
        *FLAGS, "--sim-report-comment=comment.md", "--sim-report-baseline=baseline.json", "--sim-artifacts=attempts"
    )
    assert current.ret == pytest.ExitCode.TESTS_FAILED
    note = (bundle.path / "comment.md").read_text()

    assert "1 newly failing, 1 fixed" in note
    assert f"Newly failing: <code>refund</code> / <code>{GIT}</code>" in note
    assert f"Fixed: <code>refund</code> / <code>{ADMIN}</code>" in note
    assert "Changed: scenario, criteria" in note
    assert "Unknown provenance: inputs" in note
    assert "refund me" not in note
    assert "order refunded" not in note
    attempts = json.loads((bundle.path / "out.json").read_text())["scenarios"]
    failed = next(attempt for attempt in attempts if attempt["status"] == "fail")
    artifact_dir = failed["artifact_dir"]
    assert (bundle.path / artifact_dir / "simulhausen-result.json").is_file()
    assert note.count(f"(<{job_url}/artifacts/browse/{artifact_dir}/>)") == 2
