"""Comparison metadata for declarative pytest attempts."""

from __future__ import annotations

import hashlib
import json
from itertools import takewhile
from typing import TYPE_CHECKING

from simulhausen import __version__, prompts
from simulhausen.config import get_config
from simulhausen.harbor.errors import ConfigError
from simulhausen.harbor.judge import needs_judge
from simulhausen.harbor.models import model_string
from simulhausen.http_models import helper_endpoint

if TYPE_CHECKING:
    from simulhausen.harbor.judge import Judgement
    from simulhausen.harbor.models import HelperRole
    from simulhausen.harbor.spec import ScenarioSpec


def _fingerprint(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _model(role: HelperRole, configured: str | None) -> str | None:
    try:
        model = model_string(role, None, configured)
        # Compare the endpoint as well as the model name. Never include API keys in the fingerprint.
        endpoint = helper_endpoint(model)
        return _fingerprint((model, endpoint)) if endpoint else model
    except ConfigError:
        return None


def declaration_provenance(spec: ScenarioSpec) -> dict[str, str]:
    """Fingerprint the declared scenario and configured judge without including the target."""
    config = get_config()
    scenario = spec.model_dump(
        mode="json",
        exclude={
            "criteria",
            "checks",
            "world",
            "script",
            "target",
            "score_threshold",
            "additional_context",
            "answer_reference",
            "judge_model",
        },
    )
    script = [step.model_dump(mode="json", exclude_none=True) for step in spec.steps]
    checkpoints = {i: step for i, step in enumerate(script) if "check" in step or "judge" in step}
    scenario["script"] = [dict.fromkeys(step, True) if i in checkpoints else step for i, step in enumerate(script)]
    scenario["max_turns"] = spec.max_turns or config.max_turns
    scenario["min_turns"] = spec.min_turns or config.min_turns
    if spec.uses_simulator() or any(participant.type == "simulated_user" for participant in spec.participants.values()):
        scenario["simulator_model"] = _model("simulator", spec.simulator_model)
        scenario["simulator_prompt_default"] = prompts.USER_SIMULATOR_PROMPT
    provenance = {
        "scenario": _fingerprint(scenario),
        "criteria": _fingerprint(
            {
                "criteria": spec.criteria,
                "checks": [check.model_dump(mode="json") for check in spec.checks],
                "checkpoints": checkpoints,
                "additional_context": spec.additional_context,
                "score_threshold": spec.score_threshold,
            }
        ),
        "input_config": _fingerprint(spec.world.model_dump(mode="json") if spec.world else None),
    }
    if not needs_judge(spec):
        provenance["judge"] = _fingerprint({"mode": "deterministic", "simulhausen": __version__})
    elif model := _model("judge", spec.judge_model):
        parser = config.parser_model
        provenance["judge"] = _fingerprint(
            {
                "model": model,
                "simulhausen": __version__,
                "verdict_prompt": prompts.JUDGE_VERDICT_PROMPT,
                "criterion_rules": prompts.PER_CRITERION_RULES,
                "parser_prompt": prompts.JUDGE_PARSER_PROMPT,
                "parser_model": (type(parser).__module__, type(parser).__qualname__, parser.id) if parser else None,
            }
        )
    return provenance


def observed_provenance(judgement: Judgement) -> dict[str, str]:
    """Fingerprint versioned callbacks and observed initial inputs when available."""
    spec, transcript = judgement.spec, judgement.transcript
    checks = [*spec.checks, *(step.check for step in spec.steps if step.check is not None)]
    registered = sum(check.type == "registered" for check in checks)
    providers = [
        check.provider for check in judgement.checks if check.type == "registered" and check.provider is not None
    ]
    provenance = {}
    if len(providers) == registered:
        provenance["criteria_providers"] = _fingerprint([provider.entry_point for provider in providers])
        if all(provider.version for provider in providers):
            provenance["criteria_versions"] = _fingerprint(
                [(provider.distribution, provider.version) for provider in providers]
            )

    if transcript is None:
        return provenance
    # A capture after a mutating step or agent call is outcome evidence, not an initial input.
    initial = {index for index, _ in takewhile(lambda item: item[1].capture is not None, enumerate(spec.steps))}
    captures = {snapshot.step: snapshot.value for snapshot in transcript.snapshots if snapshot.step in initial}
    generated = spec.world.generate if spec.world else {}
    if (initial or generated) and initial == captures.keys() and generated.keys() == transcript.generated_inputs.keys():
        provenance["inputs"] = _fingerprint(
            {"seed": transcript.world_seed, "generated": transcript.generated_inputs, "captures": captures}
        )
    return provenance
