"""
`python -m fact.worker --role github-job` (`fact runner --github-run`): one GitHub runners job, for one run.

The runner workflow (`templates/fact-runner.yaml`) checks the project's home out at the run's home SHA, installs fact at
its factory SHA and starts this (`docs/spec/github-runners.md`, GitHub runners: The job). It sends every
output of the process to its log file (`job_output`), so the public Actions log carries only the run id, step names,
outcomes and exit codes, and that file goes to the artifact store (`runs/<run id>/github-job/job.log`) as it grows.
It takes the project's Actions secrets out of its environment (`FACT_SECRETS`, which the runner workflow fills with
`${{ toJSON(secrets) }}`; `fact.worker.secrets.job_secrets`), from which its harnesses' secrets are filled, and refuses
the version when one is missing there. It exchanges the job's OIDC token for the run's credentials
(`github_job.JobJwts`), refuses to serve another run or another factory build, loads the home's `.fact/` as the control worker loaded it (same build id), builds the run's
sandbox images with GitHub's build cache, and runs the version's workspace activities on the `docker` runner, the
job's VM as its host, polling only `runner-github-<run_id>`. Its API calls carry the run token; its Temporal JWT is
renewed by exchanging a fresh OIDC token. Its workspace handles carry when the job started (`job_started_at`: the
runner workflow's first step records it in `FACT_JOB_STARTED`, else the process's start), from which the run counts
GitHub's 6 h job limit (`fact.sdk.github_runner`). It exits 0 once the run has ended (`github_job.RunWatch`), 1 when it could
not serve the run.
"""

import asyncio
import os
from collections.abc import Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fact.core.activity_contract import github_runner_queue
from fact.core.held_secrets import held_from_settings
from fact.core.logging import get_logger
from fact.core.runner_auth import default_machine_id
from fact.core.settings import Settings, get_settings
from fact.core.temporal_namespaces import project_namespace
from fact.worker.activity_workers import activity_workers
from fact.worker.bases import Bases
from fact.worker.client import api_http, connect
from fact.worker.github_job import JobCredentials, JobError, JobJwts, RunWatch
from fact.worker.job_output import job_output
from fact.worker.live_output import LiveOutput
from fact.worker.load_errors import WorkflowLoadError
from fact.worker.loader import ProjectWorkflows, factory_sha, load_home
from fact.worker.process import HTTP_TIMEOUT_S, stop_task
from fact.worker.registry import StaticRegistry
from fact.worker.run_github import RunGitHub, api_github
from fact.worker.runners import DockerRunner, LocalRunner
from fact.worker.runners.local import github_url
from fact.worker.sandboxes import GHA_CACHE
from fact.worker.scrubbed_output import ScrubbedCopy
from fact.worker.secrets import job_secrets
from fact.worker.temporal_jwt import keep_fresh
from fact.worker.version_checks import sandbox_images, sandbox_names
from fact.worker.version_workers import factory_activities
from temporalio.client import Client
from temporalio.worker import Worker

log = get_logger(__name__)

API_PREFIX = "/api/v1"
LOG_KEY = "runs/{run_id}/github-job/job.log"
LOG_INTERVAL_S = 5.0  # between uploads of the job's log
JOB_STARTED_VAR = "FACT_JOB_STARTED"  # the job's start (ISO 8601, UTC), which the runner workflow's first step records


@dataclass(frozen=True)
class GitHubJobOptions:
    run_id: str
    factory_sha: str
    home_sha: str
    repository: str  # the home, `owner/repo`: where the job runs
    checkout: Path  # the home checked out at `home_sha`
    cache: str | None = GHA_CACHE  # the sandbox build cache: GitHub's
    started_at: datetime | None = None  # when the job started, from which GitHub's limit counts; None: read at start
    # the project's Actions secrets (`FACT_SECRETS`), which fill its harnesses' `secret(...)`s; read at start
    secrets: Mapping[str, str] = field(default_factory=dict, repr=False)


class JobRefusedError(RuntimeError):
    """The job cannot serve its run: credentials of another run, another factory build, a version that fails."""


async def load_version(settings: Settings, credentials: JobCredentials, options: GitHubJobOptions) -> ProjectWorkflows:
    """Load the home's `.fact/` at the home SHA with the run's sandbox images, under the control worker's build id."""
    if (built := await factory_sha()) != options.factory_sha:
        msg = f"this fact is {built}, the run's factory is {options.factory_sha}: install fact at the run's SHA"
        raise JobRefusedError(msg)
    project = credentials.project
    shas = (options.home_sha, options.factory_sha)
    bases = (Bases.of(settings, github_url), None)  # a repository base at its ref's SHA now; `stock` at the factory's
    loaded = await load_home(
        project,
        options.repository,
        options.checkout,
        shas,
        settings,
        bases=bases,
        build_sandboxes=False,
        secrets=options.secrets,
    )
    checkout = loaded.checkout  # the combined `.fact/` of a home extending a base
    pool = next((p for p in loaded.pools if p.runner_workflow is not None), None)
    if pool is None:
        msg = f"project {project} declares no github pool"
        raise JobRefusedError(msg)
    names = sandbox_names(project, checkout, loaded.default_sandbox, loaded.workflows)
    return replace(loaded, pool=pool, sandbox_images=await sandbox_images(project, checkout, names, options.cache))


def job_started(environ: Mapping[str, str], now: datetime) -> datetime:
    """Return when the job started: what its first step recorded, else `now` (a little later than its start)."""
    try:
        recorded = datetime.fromisoformat(environ.get(JOB_STARTED_VAR, ""))
    except ValueError:
        return now
    return recorded if recorded.tzinfo is not None else recorded.replace(tzinfo=UTC)


def job_workers(  # noqa: PLR0913, PLR0917 - what the run's workers are built from
    client: Client,
    settings: Settings,
    http: httpx.AsyncClient,
    project: ProjectWorkflows,
    run_id: str,
    github: RunGitHub | None,
    *,
    started_at: datetime | None = None,
    secrets: Mapping[str, str] | None = None,
    held: Mapping[str, str] | None = None,
    machine_id: str | None = None,
) -> list[Worker]:
    """
    Return the version's workspace activity workers on the run's queue alone, its runner the `docker` one.

    `held`: the run's own secrets besides the settings' (`job_held`), scrubbed from what the job uploads.
    """
    queue = github_runner_queue(run_id)
    local = LocalRunner(settings, github=github)
    runner = DockerRunner(
        settings,
        project.sandbox_images,
        project.run_as,  # a default entry: `docker`, fact's default limits
        remote_url=local.remote_url,
        github=github,
        task_queue=queue,
        job_started_at=started_at,
    )
    job_env = dict(secrets or {})
    activities = factory_activities(
        settings,
        http,
        runner,
        None,
        project,
        run_github=github,
        registry=StaticRegistry(),
        secrets=lambda: job_env,
        held=held,
        machine_id=machine_id,
    )
    return activity_workers(client, project, activities, control=False, workspace_queue=queue)


async def serve_until_ended(workers: Sequence[Worker], watch: RunWatch) -> str:
    """Run the workers until the run has ended; return how it ended."""
    async with AsyncExitStack() as stack:
        for worker in workers:
            await stack.enter_async_context(worker)
        return await watch.ended()


def job_held(credentials: JobCredentials) -> dict[str, str]:
    """Return the secrets the exchange gave the job, by name: its run token (no harness credential: fact stores none)."""
    return {"run token": credentials.session}


async def _serve_run(  # noqa: PLR0913, PLR0917 - what serving the run needs
    settings: Settings,
    credentials: JobCredentials,
    options: GitHubJobOptions,
    jwts: JobJwts,
    http: httpx.AsyncClient,
    live: LiveOutput,
) -> str:
    async with AsyncExitStack() as stack:
        stack.push_async_callback(stop_task, asyncio.get_running_loop().create_task(live.run()))
        project = await load_version(settings, credentials, options)
        namespace = project_namespace(settings.temporal, credentials.project)  # the run's: its JWT reaches only it
        client = await connect(settings, api_key=credentials.temporal.token, namespace=namespace)
        refreshing = asyncio.get_running_loop().create_task(keep_fresh(client, jwts, credentials.temporal))
        stack.push_async_callback(stop_task, refreshing)
        github = await api_github(http, settings.api_url, settings.github_api_url)
        workers = job_workers(
            client,
            settings,
            http,
            project,
            options.run_id,
            github,
            started_at=options.started_at,
            secrets=options.secrets,
            held=job_held(credentials),
            machine_id=default_machine_id(),
        )
        return await serve_until_ended(workers, RunWatch(http, settings.api_url, options.run_id))


async def _serve(settings: Settings, credentials: JobCredentials, options: GitHubJobOptions, jwts: JobJwts) -> int:
    """Serve the run; log how the job ended, then upload the job's log a last time so the store has the end."""
    headers = {"Authorization": f"Bearer {credentials.session}"}
    async with api_http(settings, HTTP_TIMEOUT_S, headers) as http:
        base = settings.api_url.rstrip("/") + API_PREFIX
        job_log = settings.data_dir / "github-job" / f"{options.run_id}.log"
        held = held_from_settings(settings) | job_held(credentials)
        copy = ScrubbedCopy(job_log, lambda: held)
        live = LiveOutput(http, base, {LOG_KEY.format(run_id=options.run_id): copy}, LOG_INTERVAL_S, followable=False)
        code, reason = 1, "cancelled"
        try:
            code, reason = 0, await _serve_run(settings, credentials, options, jwts, http, live)
        except Exception as exc:  # noqa: BLE001 - whatever stops the job is logged to its log, never to the public one
            code, reason = 1, _failed(options.run_id, exc)
        finally:
            _ended(options.run_id, code, reason)
            await live.flush(final=True)
        return code


def _failed(run_id: str, exc: Exception) -> str:
    """Log why the job failed to the job's log (with its traceback when unexpected); return the end's reason."""
    if isinstance(exc, (JobError, JobRefusedError, WorkflowLoadError, httpx.HTTPError)):
        log.error("github_job_failed", run_id=run_id, error=str(exc) or type(exc).__name__)
    else:
        log.error("github_job_failed", run_id=run_id, error=type(exc).__name__, exc_info=exc)
    return "failed"


def _ended(run_id: str, code: int, reason: str) -> None:
    log.info("github_job_ended", run_id=run_id, reason=reason, exit_code=code)


def _own(credentials: JobCredentials, run_id: str) -> JobCredentials:
    """Return the credentials when they are the run's; the job serves no other run."""
    if credentials.run_id != run_id:
        msg = f"the job's credentials are for run {credentials.run_id}, not {run_id}"
        raise JobRefusedError(msg)
    return credentials


async def _run(settings: Settings, options: GitHubJobOptions) -> int:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S) as plain:
        jwts = JobJwts(plain, settings.api_url, settings.github_runners.audience, dict(os.environ))
        try:
            credentials = _own(await jwts.exchange(), options.run_id)
        except Exception as exc:  # noqa: BLE001 - logged to the job's log, never to the public one
            _ended(options.run_id, 1, _failed(options.run_id, exc))
            return 1
        return await _serve(settings, credentials, options, jwts)


async def run_github_job(options: GitHubJobOptions, settings: Settings | None = None) -> int:
    """Serve the run until it ends; return the process's exit code."""
    settings = settings or get_settings()
    if options.started_at is None:
        options = replace(options, started_at=job_started(os.environ, datetime.now(UTC)))
    if not options.secrets:  # out of the environment at once, so no command the job starts inherits them
        options = replace(options, secrets=job_secrets(os.environ))
    job_log = settings.data_dir / "github-job" / f"{options.run_id}.log"
    with job_output(job_log, settings.env):
        log.info("github_job_started", run_id=options.run_id)
        try:
            return await _run(settings, options)
        except Exception as exc:  # noqa: BLE001 - a traceback on the real stderr would be public
            _ended(options.run_id, 1, _failed(options.run_id, exc))
            return 1
