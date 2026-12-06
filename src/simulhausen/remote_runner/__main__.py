from __future__ import annotations

import argparse
import asyncio
import os
import tomllib
from pathlib import Path

from simulhausen.remote_runner.client import AdminClient, AdminProtocolError
from simulhausen.remote_runner.execution import ScenarioExecutor
from simulhausen.remote_runner.models import RunnerConfig
from simulhausen.remote_runner.registry import EnvironmentRegistry
from simulhausen.remote_runner.runner import PullRunner
from simulhausen.remote_runner.store import SpoolBusy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m simulhausen.remote_runner")
    parser.add_argument(
        "--config", type=Path, required=True, help="developer-owned runner and environment registry TOML"
    )
    parser.add_argument("--once", action="store_true", help="flush buffered evidence, claim at most one job, then exit")
    args = parser.parse_args(argv)
    data = tomllib.loads(args.config.read_text())
    settings = data.get("runner")
    if not isinstance(settings, dict):
        parser.error("the config needs a [runner] table")
    token_variable = settings.get("token_env", "SIMULHAUSEN_RUNNER_TOKEN")
    if not isinstance(token_variable, str) or not token_variable.isascii() or not token_variable.isidentifier():
        parser.error("runner.token_env must name an environment variable")
    token = os.environ.get(token_variable)
    if not token:
        parser.error("the configured runner token environment variable is not set")
    environment = settings.get("environment")
    if not isinstance(environment, str) or not environment:
        parser.error("runner.environment must name one registered environment")
    state_dir = Path(settings.get("state_dir", ".simulhausen-runner"))
    if not state_dir.is_absolute():
        state_dir = args.config.parent / state_dir
    config = RunnerConfig(
        url=settings["url"],
        token=token,
        state_dir=state_dir,
        environment=environment,
        poll_interval=settings.get("poll_interval", 1.0),
        heartbeat_interval=settings.get("heartbeat_interval", 10.0),
        request_timeout=settings.get("request_timeout", 30.0),
        event_batch_size=settings.get("event_batch_size", 100),
        event_batch_bytes=settings.get("event_batch_bytes", 4 * 1024 * 1024),
    )
    registry = EnvironmentRegistry.from_file(args.config, environment)
    runner = PullRunner(
        config,
        executor=ScenarioExecutor(registry, AdminClient(config), sensitive_env=(token_variable,)),
    )
    try:
        if args.once:
            asyncio.run(runner.run_once())
        else:
            asyncio.run(runner.run_forever())
    except (AdminProtocolError, SpoolBusy) as exc:
        parser.exit(1, f"remote runner: {exc}\n")
    except KeyboardInterrupt:
        pass
    finally:
        runner.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
