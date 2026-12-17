"""The ``simulhausen`` command line (also ``python -m simulhausen``).

Two command groups. ``simulhausen report diff`` compares two JSON reports (see
:mod:`simulhausen.diff`). ``simulhausen harbor`` runs scenarios inside Harbor task
containers (see :mod:`simulhausen.harbor`). The exit codes tell apart what Harbor, the
Harbor agents and a CI job need to know:

* 0: done; for ``judge`` and ``run``, a reward was written;
* 1: a usage or configuration error, nothing was played, graded or compared;
* 2: the scenario could not be verified: ``play`` hit a harness failure (the transcript
  is still written), or ``judge``/``run`` came to WARN and wrote no reward;
* 3: ``report diff --fail-on-regression`` found a pass-rate decline with no known change to its comparison basis.

An error of the agent under test is not a harness failure: ``play`` exits 0 and the judge
grades it FAIL. Harbor records a failed agent phase as an errored trial and retries those
under ``--max-retries``, which would replace a real FAIL with whichever attempt passes.

Harbor itself ignores the verifier's exit code (only ``reward.json`` counts), so these
codes are for people reading the logs and for the agent that runs ``play``.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final, NoReturn

from simulhausen import __version__
from simulhausen._comment_budget import comment_max_bytes
from simulhausen._report_locale import REPORT_LOCALES, ReportMessages
from simulhausen._snapshot_report import failure_summary, snapshot_details, snapshot_title
from simulhausen.diff import diff_reports, load_report
from simulhausen.events import _EventFileError, event_streams
from simulhausen.harbor.errors import ConfigError
from simulhausen.harbor.export import DEFAULT_ENV, DEFAULT_ORG, DEFAULT_PIP, EXPORT_MODES, ExportOptions, export_tasks
from simulhausen.harbor.judge import (
    REWARD_MODES,
    WARN_REWARDS,
    judge_transcript,
    remove_stale_results,
    unreadable_transcript,
    write_judge_outputs,
)
from simulhausen.harbor.paths import AGENT_LOGS_DIR, DEFAULT_TRANSCRIPT, REWARD_FILE, TRANSCRIPT_FILE, VERIFIER_LOGS_DIR
from simulhausen.harbor.play import play, play_and_judge
from simulhausen.harbor.spec import load_scenarios, select_scenario
from simulhausen.harbor.targets import resolve_target_config
from simulhausen.harbor.transcript import TranscriptError, read_transcript, remove_play_outputs, write_play_outputs
from simulhausen.watch import watch_command

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from simulhausen.harbor.judge import Judgement
    from simulhausen.harbor.spec import ScenarioSpec
    from simulhausen.harbor.transcript import Transcript

__all__ = ["EXIT_OK", "EXIT_REGRESSION", "EXIT_UNVERIFIED", "EXIT_USAGE", "build_parser", "main"]

EXIT_OK: Final = 0
EXIT_USAGE: Final = 1
EXIT_UNVERIFIED: Final = 2
EXIT_REGRESSION: Final = 3


class _Parser(argparse.ArgumentParser):
    """argparse exits with 2 on a usage error; here 2 means "not verified", so use 1."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


# -- commands ------------------------------------------------------------------


def _load(args: argparse.Namespace) -> ScenarioSpec:
    return select_scenario(load_scenarios(args.scenario), args.id, args.scenario)


def _report_play(out: Path, transcript: Transcript) -> None:
    print(
        f"{transcript.scenario.id}: {transcript.turns} turn(s), stop reason {transcript.stop_reason}; "
        f"transcript written to {out / TRANSCRIPT_FILE}"
    )
    if not transcript.finished:
        kind = "harness failure" if transcript.harness_error else "error"
        print(f"the dialogue did not finish ({kind}): {transcript.error}", file=sys.stderr)


def _cmd_play(args: argparse.Namespace) -> int:
    # First, so that even a configuration error leaves no old dialogue for a later judge to grade as new.
    remove_play_outputs(args.out)
    spec = _load(args)
    target = resolve_target_config(spec, target_json=args.target_json, target_file=args.target_file)
    transcript = asyncio.run(
        play(
            spec,
            target,
            model=args.model,
            on_progress=lambda partial: write_play_outputs(args.out, partial, locale=args.locale),
            keep_dialogue_on_cancel=True,
        )
    )
    write_play_outputs(args.out, transcript, locale=args.locale)
    _report_play(args.out, transcript)
    # Only a harness failure is a failed agent phase; an agent's own error is graded FAIL (see above).
    return EXIT_UNVERIFIED if transcript.harness_error else EXIT_OK


def _finish_judgement(args: argparse.Namespace, judgement: Judgement) -> int:
    reward = write_judge_outputs(args.out, judgement, args.rewards, args.warn_reward, locale=args.locale)
    result = judgement.result
    msg = ReportMessages(args.locale)
    print(f"{result.status.value.upper()} {judgement.spec.id}")
    if reason := failure_summary(result):
        print(f"  {reason}")
    for graded in judgement.criteria:
        print(f"  criterion {graded.number} {graded.verdict.status}: {graded.verdict.criterion}")
    snapshots = {check.number: check for check in result._snapshot_report.checks} if result._snapshot_report else {}
    for check in judgement.checks:
        if (snapshot := snapshots.get(check.number)) is None:
            print(f"  check {check.number} {check.status}: {check.label}")
            continue
        label = snapshot_title(snapshot, msg)
        print(
            "  "
            + msg("Check {number} ({status}): {label}", number=check.number, status=msg.text(check.status), label=label)
        )
        for line in snapshot_details(snapshot, check.passed is True, msg):
            print(f"    {line}")
    if reward is None:
        print(f"no {REWARD_FILE} written: WARN is not a verdict (--warn-reward zero writes a reward of 0)")
        return EXIT_UNVERIFIED
    print(f"{REWARD_FILE}: {json.dumps(reward)}")
    return EXIT_OK


def _cmd_judge(args: argparse.Namespace) -> int:
    # First, so that even a configuration error (exit 1) leaves no old reward behind.
    remove_stale_results(args.out)
    spec = _load(args)
    spec.require_gradable()
    try:
        transcript = read_transcript(args.transcript)
    except TranscriptError as exc:
        judgement = unreadable_transcript(spec, str(exc))
    else:
        judgement = asyncio.run(judge_transcript(spec, transcript, model=args.model))
        if args.trial_recording:
            judgement.result.target_calls_replayed = False
    return _finish_judgement(args, judgement)


def _cmd_run(args: argparse.Namespace) -> int:
    # First, so that even a configuration error (exit 1) leaves no old reward or dialogue behind.
    remove_stale_results(args.out)
    remove_play_outputs(args.out)
    spec = _load(args)
    spec.require_gradable()
    target = resolve_target_config(spec, target_json=args.target_json, target_file=args.target_file)

    def played(transcript: Transcript) -> None:
        write_play_outputs(args.out, transcript, locale=args.locale)
        _report_play(args.out, transcript)

    judgement = asyncio.run(
        play_and_judge(
            spec,
            target,
            model=args.model,
            on_progress=lambda partial: write_play_outputs(args.out, partial, locale=args.locale),
            on_played=played,
            keep_dialogue_on_cancel=True,
        )
    )
    return _finish_judgement(args, judgement)


def _cmd_export(args: argparse.Namespace) -> int:
    options = ExportOptions(
        output_dir=args.output_dir,
        mode=args.mode,
        org=args.org,
        simulhausen_spec=args.simulhausen_spec,
        pip=args.pip or DEFAULT_PIP,
        env=args.env or DEFAULT_ENV,
        compose=args.compose,
        agent_timeout=args.agent_timeout,
        verifier_timeout=args.verifier_timeout,
        ids=args.ids,
        overwrite=args.overwrite,
        rewards=args.rewards,
        warn_reward=args.warn_reward,
    )
    written = export_tasks(args.scenario_files, options)
    for task_dir in written:
        print(task_dir)
    agent = _harbor_agent_hint(written) if options.mode == "agent" else "nop"
    print(f"{len(written)} task(s) written; run them with: harbor run -p {options.output_dir} -a {agent}")
    return EXIT_OK


# The Harbor agent (simulhausen.harbor.agents) for each target type, with its required options;
# any other type (or a mix) runs with the generic SimulhausenAgent.
_HARBOR_AGENTS: Final = {
    "agentos": "AgentOSAgent --ak base_url=...",
    "openai-chat": "OpenAIChatAgent --ak base_url=...",
    "a2a": "A2AAgent --ak url=...",
    "langgraph": "LangGraphAgent --ak base_url=... --ak assistant_id=...",
}


def _cmd_report_diff(args: argparse.Namespace) -> int:
    try:
        max_bytes = comment_max_bytes(args.comment_max_bytes, locale=args.locale)
        diff = diff_reports(load_report(args.base), load_report(args.head), tolerance=args.tolerance)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    outputs = (
        (args.md, lambda: diff.to_markdown(locale=args.locale)),
        (
            args.comment,
            lambda: diff.to_comment(locale=args.locale, max_bytes=max_bytes, include_answers=args.comment_answers),
        ),
        (args.json, lambda: json.dumps(diff.to_dict(), ensure_ascii=False, indent=2)),
    )
    for path, render in outputs:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render(), encoding="utf-8", newline="\n")
    print(diff.to_text(locale=args.locale))
    return EXIT_REGRESSION if args.fail_on_regression and diff.has_regressions else EXIT_OK


def _cmd_report_fit(args: argparse.Namespace) -> int:
    from simulhausen.report_fit import fit_report, gitlab_artifact_url

    msg = ReportMessages(args.locale)
    try:
        body = args.report.read_bytes().decode("utf-8")
        note = fit_report(
            body,
            max_bytes=args.max_bytes,
            full_report_url=args.full_report_url or gitlab_artifact_url(args.report),
            locale=args.locale,
        )
        if args.output is None:
            sys.stdout.buffer.write(note.encode("utf-8"))
        else:
            if args.output.exists() and args.report.samefile(args.output):
                raise ConfigError(msg("Choose a comment output different from the full report"))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes(note.encode("utf-8"))
    except (ValueError, OSError) as exc:
        raise ConfigError(str(exc)) from exc
    return EXIT_OK


def _harbor_agent_hint(task_dirs: list[Path]) -> str:
    """The Harbor agent for agent-mode tasks, picked by the target type their scenarios name."""
    kinds = {(load_scenarios(task / "environment" / "scenario.json")[0].target or {}).get("type") for task in task_dirs}
    kind = kinds.pop() if len(kinds) == 1 else None
    agent = _HARBOR_AGENTS.get(kind) if isinstance(kind, str) else None
    return f"simulhausen.harbor:{agent or 'SimulhausenAgent --ak target=...'}"


# -- parser --------------------------------------------------------------------


def _scenario_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scenario", required=True, type=Path, metavar="PATH", help="scenario file (.toml or .json)")
    parser.add_argument("--id", metavar="ID", help="scenario to use when the file holds several")
    parser.add_argument("--model", metavar="M", help="model string for the simulator and the judge")
    parser.add_argument(
        "--locale", choices=REPORT_LOCALES, default="en", help="language for the Markdown transcript (default: en)"
    )
    parser.add_argument(
        "--events-dir", type=Path, metavar="DIR", help="live JSONL file directory (default: OUT/events)"
    )


def _target_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--target-json", metavar="JSON", help="the agent under test, as a JSON target object")
    group.add_argument("--target-file", type=Path, metavar="PATH", help="a JSON file with the target object")


def _reward_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--rewards", choices=REWARD_MODES, default="binary", help="reward.json shape (default: %(default)s)"
    )
    parser.add_argument(
        "--warn-reward",
        choices=WARN_REWARDS,
        default="skip",
        help="what a WARN writes: no reward.json, or a reward of 0 (default: %(default)s)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="simulhausen", description="simulhausen: simulation testing for AI agents.")
    parser.add_argument("--version", action="version", version=f"simulhausen {__version__}")
    commands = parser.add_subparsers(metavar="COMMAND", required=True)
    watch = commands.add_parser("watch", help="follow one attempt's JSONL event stream")
    watch.add_argument("file", type=Path, metavar="FILE")
    watch.add_argument("--once", action="store_true", help="show the last recorded state and exit")
    watch.set_defaults(handler=watch_command)
    report = commands.add_parser(
        "report", help="work with simulation reports", description="Compare results or prepare a report for review."
    )
    report_commands = report.add_subparsers(metavar="COMMAND", required=True)
    fit = report_commands.add_parser("fit", help="fit an existing detailed Markdown report into a CI comment")
    fit.add_argument("report", type=Path, help="the full Markdown file generated by --sim-report-md")
    fit.add_argument("--output", type=Path, help="write the comment here (default: standard output)")
    fit.add_argument("--max-bytes", type=int, help="UTF-8 byte budget for the complete comment")
    fit.add_argument("--full-report-url", help="the archived full report URL (detected on GitLab CI)")
    fit.add_argument("--locale", choices=REPORT_LOCALES, default="en", help="language for the omission notice")
    fit.set_defaults(handler=_cmd_report_fit)
    diff_parser = report_commands.add_parser(
        "diff",
        help="compare a run with a baseline run",
        description="Compare two --sim-report JSON files, including outcome and comparison-basis changes.",
    )
    diff_parser.add_argument("base", type=Path, metavar="BASE", help="the report to measure against (e.g. main)")
    diff_parser.add_argument("head", type=Path, metavar="HEAD", help="the report of this run")
    diff_parser.add_argument("--md", type=Path, metavar="PATH", help="write the detailed Markdown artifact to PATH")
    diff_parser.add_argument("--comment", type=Path, metavar="PATH", help="write a short CI comment")
    diff_parser.add_argument(
        "--comment-answers", action="store_true", help="include single-turn questions and answers from both input files"
    )
    diff_parser.add_argument(
        "--comment-max-bytes",
        metavar="BYTES",
        help="limit the UTF-8 bytes in the CI comment (default: 900000 on GitLab CI, elsewhere 60000)",
    )
    diff_parser.add_argument("--json", type=Path, metavar="PATH", help="write the comparison as JSON to PATH")
    diff_parser.add_argument(
        "--locale",
        choices=REPORT_LOCALES,
        default="en",
        help="language for human-readable comparison reports (default: en)",
    )
    diff_parser.add_argument(
        "--tolerance",
        type=float,
        default=0.0,
        metavar="FRACTION",
        help="how far a scenario's pass rate (0-1) may move before it counts (default: %(default)s)",
    )
    diff_parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help=f"exit {EXIT_REGRESSION} for a pass-rate decline when no change to the comparison basis is known",
    )
    diff_parser.set_defaults(handler=_cmd_report_diff)
    harbor = commands.add_parser(
        "harbor",
        help="run scenarios as Harbor tasks",
        description="Run simulhausen scenarios inside Harbor task containers, or export them as Harbor tasks.",
    )
    harbor_commands = harbor.add_subparsers(metavar="COMMAND", required=True)

    play_parser = harbor_commands.add_parser("play", help="play the dialogue with the agent under test (agent phase)")
    _scenario_arguments(play_parser)
    _target_arguments(play_parser)
    play_parser.add_argument("--out", type=Path, default=Path(AGENT_LOGS_DIR), metavar="DIR")
    play_parser.set_defaults(handler=_cmd_play)

    judge_parser = harbor_commands.add_parser("judge", help="grade a recorded dialogue and write reward.json")
    _scenario_arguments(judge_parser)
    judge_parser.add_argument("--transcript", type=Path, default=Path(DEFAULT_TRANSCRIPT), metavar="PATH")
    judge_parser.add_argument(
        "--trial-recording", action="store_true", help="use timings from the play phase of this same Harbor trial"
    )
    judge_parser.add_argument("--out", type=Path, default=Path(VERIFIER_LOGS_DIR), metavar="DIR")
    _reward_arguments(judge_parser)
    judge_parser.set_defaults(handler=_cmd_judge)

    run_parser = harbor_commands.add_parser("run", help="play and grade in one go (verifier-only tasks)")
    _scenario_arguments(run_parser)
    _target_arguments(run_parser)
    run_parser.add_argument("--out", type=Path, default=Path(VERIFIER_LOGS_DIR), metavar="DIR")
    _reward_arguments(run_parser)
    run_parser.set_defaults(handler=_cmd_run)

    export_parser = harbor_commands.add_parser("export", help="render scenario files into Harbor task directories")
    export_parser.add_argument("scenario_files", nargs="+", type=Path, metavar="SCENARIO_FILE")
    export_parser.add_argument("--output-dir", required=True, type=Path, metavar="DIR")
    export_parser.add_argument(
        "--mode",
        choices=EXPORT_MODES,
        default="agent",
        help="agent: a Harbor agent plays, the verifier judges; verifier: the verifier does both "
        "(default: %(default)s)",
    )
    export_parser.add_argument(
        "--org", default=DEFAULT_ORG, help="Harbor task names are ORG/<id> (default: %(default)s)"
    )
    export_parser.add_argument("--simulhausen-spec", metavar="REQ", help="pip requirement for simulhausen in the image")
    # One value per flag, repeated: a flag taking several values would swallow the scenario files after it.
    export_parser.add_argument(
        "--pip",
        action="append",
        metavar="REQ",
        help="extra requirement for the image, repeatable (defaults depend on the helper models)",
    )
    export_parser.add_argument(
        "--env",
        action="append",
        metavar="NAME",
        help="host variable the verifier gets, repeatable (default: OPENAI_API_KEY)",
    )
    export_parser.add_argument("--compose", type=Path, metavar="FILE", help="docker-compose.yaml for the task")
    export_parser.add_argument("--agent-timeout", type=float, metavar="SEC")
    export_parser.add_argument("--verifier-timeout", type=float, metavar="SEC")
    export_parser.add_argument("--ids", action="append", metavar="ID", help="export only this scenario, repeatable")
    export_parser.add_argument("--overwrite", action="store_true", help="replace task directories export wrote before")
    _reward_arguments(export_parser)
    export_parser.set_defaults(handler=_cmd_export)
    return parser


@contextlib.contextmanager
def _console_logging() -> Generator[None]:
    """Log simulhausen's progress (every message, every warning) to stderr while a command runs."""
    package_logger = logging.getLogger("simulhausen")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    previous_level = package_logger.level
    package_logger.addHandler(handler)
    if package_logger.getEffectiveLevel() > logging.INFO:
        package_logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        package_logger.removeHandler(handler)
        package_logger.setLevel(previous_level)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; returns the exit code (see the module docstring)."""
    args = build_parser().parse_args(argv)
    with _console_logging():
        try:
            if hasattr(args, "events_dir"):
                with event_streams(
                    args.events_dir or args.out / "events",
                    on_open=lambda path: print(f"Live events: {path}", file=sys.stderr, flush=True),
                ):
                    return args.handler(args)
            return args.handler(args)
        except ConfigError as exc:
            print(f"simulhausen: error: {exc}", file=sys.stderr)
            return EXIT_USAGE
        except _EventFileError as exc:
            print(f"simulhausen: {exc}", file=sys.stderr)
            return EXIT_UNVERIFIED
