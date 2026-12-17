"""
`python -m fact.worker --role control|runner [--generation ID]`: run one of the worker's two roles until interrupted.

`--role github-job` (`fact runner --github-run`) is a GitHub runners job serving one run (`--run-id`, `--factory-sha`,
`--home-sha`, `--repository`, `--checkout`) until it ends, its output kept off stdout (`github_job_role.py`).

The control worker (`control_role.py`) runs the workflows and the control activities; the runner (`runner_role.py`,
`fact runner`, with `--pool`, `--slots` and `--machine-id`) runs everything that touches a workspace. `fact dev` runs
one of each per worker generation. With `--generation`, a process serves that worker generation (`generation.py`):
each project at the generation's home SHA, and only the newest generation makes its versions current. Without it,
every project at its head, made current. Every activity heartbeats through `heartbeats.HeartbeatInterceptor`; no
activity reads the run's experiments (only workflow code does, `self.experiment`). Started by `fact dev`, a process stops once its stop file appears (`process.py`).
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from fact.core.logging import get_logger
from fact.worker.control_role import run_control
from fact.worker.github_job_role import GitHubJobOptions, run_github_job
from fact.worker.process import cancel_on_ctrl_break, cancel_on_stop_file
from fact.worker.runner_role import GenerationGoneError, RunnerOptions, run_runner

ROLES = ("control", "runner", "github-job")
JOB_ARGS = ("run_id", "factory_sha", "home_sha", "repository")


async def run(role: str, generation: str | None = None, options: RunnerOptions | None = None) -> None:
    cancel_on_ctrl_break()
    cancel_on_stop_file()
    if role == "control":
        await run_control(generation)
    else:
        await run_runner(generation, options)


def _args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fact.worker")
    parser.add_argument(
        "--role",
        choices=ROLES,
        required=True,
        help="control: workflows; runner: workspaces; github-job: one run in a GitHub runners job",
    )
    parser.add_argument("--generation", help="the worker generation to serve (`<data_dir>/run/generations/<id>.json`)")
    parser.add_argument(
        "--pool",
        action="append",
        default=[],
        help="runner: a pool to serve, <project>/<pool>, beside `runner.pools` (repeatable; its token in its entry)",
    )
    parser.add_argument(
        "--slots", type=int, help="runner: workspaces held at once per pool (default: its entry's, else 1)"
    )
    parser.add_argument("--machine-id", help="runner: this machine's id in its queue (default: the host name)")
    parser.add_argument("--run-id", help="github-job: the run it serves")
    parser.add_argument("--factory-sha", help="github-job: the run's factory SHA, the fact it runs")
    parser.add_argument("--home-sha", help="github-job: the run's home SHA, checked out at --checkout")
    parser.add_argument(
        "--repository", default=os.environ.get("GITHUB_REPOSITORY"), help="github-job: the home, owner/repo"
    )
    parser.add_argument("--checkout", default=".", help="github-job: the home's checkout (default: here)")
    args = parser.parse_args(argv)
    if args.slots is not None and args.slots < 1:
        parser.error("--slots must be at least 1")
    if args.role == "github-job" and (missing := [a for a in JOB_ARGS if not getattr(args, a)]):
        parser.error("--role github-job needs " + ", ".join("--" + a.replace("_", "-") for a in missing))
    return args


def _job(args: argparse.Namespace) -> GitHubJobOptions:
    return GitHubJobOptions(args.run_id, args.factory_sha, args.home_sha, args.repository, Path(args.checkout))


def main(argv: list[str] | None = None) -> None:
    args = _args(argv)
    if args.role == "github-job":
        sys.exit(asyncio.run(run_github_job(_job(args))))
    options = RunnerOptions(pools=tuple(args.pool), slots=args.slots, machine_id=args.machine_id)
    log = get_logger("fact.worker")
    try:
        asyncio.run(run(args.role, args.generation, options))
    except KeyboardInterrupt, asyncio.CancelledError:
        log.info("worker_stopped", role=args.role)
    except (GenerationGoneError, ValueError) as exc:
        log.error("worker_not_started", role=args.role, error=str(exc))  # noqa: TRY400
        sys.exit(f"fact worker: {exc}")


if __name__ == "__main__":
    main()
