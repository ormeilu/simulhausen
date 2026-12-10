#!/bin/sh
# Run from the checkout root with uv, Harbor and Docker Compose. Use a fresh output directory.
set -eu
out=${1:?pass a fresh output directory for the Harbor tasks and results}
mkdir "$out"
uv build --wheel --out-dir "$out/wheels"
uv run python - "$out/tasks" <<'PYTHON'
import sys
from pathlib import Path
from simulhausen.harbor.export import ExportOptions, export_tasks

export_tasks([Path("examples/refund-once.toml")], ExportOptions(output_dir=Path(sys.argv[1]), env=(), pip=()))
PYTHON
env_dir="$out/tasks/refund-once/environment"
cp "$out"/wheels/*.whl examples/refund_agent.py "$env_dir/"
# Exercise the wheel built from this checkout, including unreleased snapshot support.
cat > "$env_dir/Dockerfile" <<'DOCKER'
FROM python:3.12-slim
COPY *.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl
COPY scenario.json /simulhausen/scenario.json
COPY refund_agent.py /opt/demo/refund_agent.py
ENV PYTHONPATH=/opt/demo
DOCKER
for variant in correct duplicate; do
    duplicate=false
    if [ "$variant" = duplicate ]; then duplicate=true; fi
    target='target={"type":"python","factory":"refund_agent:refund_target","scripted":true,"allow_duplicate":'"$duplicate"'}'
    uv run harbor run -p "$out/tasks" -a simulhausen.harbor:SimulhausenAgent --ak "$target" \
        --job-name "$variant" --jobs-dir "$out/jobs" --force-build -y
    uv run python - "$out/jobs/$variant" "$variant" <<'PY'
import json
import sys
from pathlib import Path

[report] = Path(sys.argv[1]).glob("*/verifier/simulhausen-result.json")
result = json.loads(report.read_text())
correct = sys.argv[2] == "correct"
assert result["status"] == ("pass" if correct else "fail"), result
assert [check["passed"] for check in result["checks"]] == [True, True, correct], result
assert result["reward"]["reward"] == int(correct), result
trial_dir = report.parent.parent
[agent_stream] = (trial_dir / "agent/simulhausen/events").glob("*.jsonl")
[judge_stream] = (report.parent / "events").glob("*.jsonl")
for stream in (agent_stream, judge_stream):
    events = [json.loads(line) for line in stream.read_text().splitlines()]
    assert {e["attempt_id"] for e in events} == {result["attempt_id"]}, stream
    assert events[0]["phase"] == "started" and events[-1]["phase"] == "ended", stream
    if stream == agent_stream:
        refunds = [e for e in events if e["kind"] == "tool" and e["phase"] == "started" and e["name"] == "issue_refund"]
        assert len(refunds) == 2, events
    else:
        assert events[-1]["verdict"] == result["status"], stream
        checks = [e["verdict"] for e in events if e["kind"] == "check" and e["phase"] == "ended"]
        assert checks == ["pass", "pass", result["status"]], checks
print(report, result["status"], result["checks"][-1]["label"])
PY
done
