"""
`python -m fact.worker --role control|runner [--generation ID]`: run one of the worker's two roles until interrupted.

The control worker (`control_role.py`) runs the workflows and the control activities; the runner (`runner_role.py`,
`fact runner`, with `--pool`, `--slots` and `--machine-id`) runs everything that touches a workspace. `fact dev` runs
one of each per worker generation. With `--generation`, a process serves that worker generation (`generation.py`):
each project at the generation's home SHA, and only the newest generation makes its versions current. Without it,
every project at its head, made current. Every activity heartbeats through `heartbeats.HeartbeatInterceptor`, and
reads the run's experiments, which every workflow worker adds to each activity call, through
`experiments.run_experiments()`. Started by `fact dev`, a process stops once its stop file appears (`process.py`).
"""

import argparse
import asyncio
import sys

from fact.core.logging import get_logger
from fact.worker.control_role import run_control
from fact.worker.process import cancel_on_ctrl_break, cancel_on_stop_file
from fact.worker.runner_role import GenerationGoneError, RunnerOptions, run_runner
from fact.worker.sandboxes import DockerUnavailableError

ROLES = ("control", "runner")


async def run(role: str, generation: str | None = None, options: RunnerOptions | None = None) -> None:
    cancel_on_ctrl_break()
    cancel_on_stop_file()
    if role == "control":
        await run_control(generation)
    else:
        await run_runner(generation, options)


def _args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fact.worker")
    parser.add_argument("--role", choices=ROLES, required=True, help="control: workflows; runner: workspaces")
    parser.add_argument("--generation", help="the worker generation to serve (`<data_dir>/run/generations/<id>.json`)")
    parser.add_argument("--pool", help="runner: the runner pool to serve (default: every pool of the settings)")
    parser.add_argument("--slots", type=int, help="runner: workspaces held at once per pool (default: its cap)")
    parser.add_argument("--machine-id", help="runner: this machine's id in its queue (default: the host name)")
    args = parser.parse_args(argv)
    if args.slots is not None and args.slots < 1:
        parser.error("--slots must be at least 1")
    return args


def main(argv: list[str] | None = None) -> None:
    args = _args(argv)
    options = RunnerOptions(pool=args.pool, slots=args.slots, machine_id=args.machine_id)
    log = get_logger("fact.worker")
    try:
        asyncio.run(run(args.role, args.generation, options))
    except KeyboardInterrupt, asyncio.CancelledError:
        log.info("worker_stopped", role=args.role)
    except DockerUnavailableError as exc:  # a project uses the docker pool: a runner without Docker cannot serve it
        log.error("docker_unavailable", error=str(exc))  # noqa: TRY400 - the message is enough
        sys.exit(f"fact worker: {exc}")
    except (GenerationGoneError, ValueError) as exc:
        log.error("worker_not_started", role=args.role, error=str(exc))  # noqa: TRY400
        sys.exit(f"fact worker: {exc}")


if __name__ == "__main__":
    main()
