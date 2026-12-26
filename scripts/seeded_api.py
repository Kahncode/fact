"""
Run the API on a temporary database seeded with sample runs, for the web UI's Playwright scenarios.

The main project, `demo`, is paused, not internal and public (signed out it opens read only, `web/e2e/public.spec.ts`), and has a
local home whose `.fact/` holds its settings and one workflow file. The local sign-in's user is its `admin`, so it is listed.
The private project `vault` has a viewer, a member and an admin, whose session cookies `--roles-file` writes out
(`seeded_roles.py`, `web/e2e/roles.spec.ts`). The project `empty` is active, not internal, its home
`example/empty` on the fake GitHub, with no task, run or notification, so each of its tabs shows its empty state; the
local sign-in's user is its `admin` (`seeded_empty.py`). `--bare` seeds no project at all, for the factory with no projects (`scripts/seeded_factory.py` passes it through; Playwright never does).
The GitHub App is a fake reaching a few more repositories to register (`scripts/seeded_github.py`).

`uv run python scripts/seeded_api.py --port 8765 --token-file <path>`. It seeds a template (`write_template`), then
serves the API on a copy of it, which `POST /seeded/reset` swaps for a fresh one (`SeededServer`). `--write-template
<dir>` seeds a template and exits, and `--template <dir>` serves one instead of seeding: Playwright seeds one per run
(`web/e2e/global-setup.ts`), and each worker starts its own API on it with `--port 0` (the port printed once it answers)
and resets it before every scenario (`web/e2e/fixtures.ts`). The data folder is removed when the server stops. Auth is
on as in `fact dev`: the seeding calls send the local provider's token, which `--token-file` copies out for the
Playwright scenarios to sign in with (`web/e2e/fixtures.ts`). Runs, steps, outputs and notifications are seeded through the API's own routes, so
they are stored as the worker would store them, all of workflow `standard`: a failed run (`run_failed`), a passed one
with a PR to review (`prs_ready`), a running one of `gh:example/demo#2` waiting at a gate (`gate_waiting`), one whose checks looped, and one
running its agent step, whose output a scenario appends to (`seeded_live`), and the onboarding project `widgets`, nothing
run for it (`seeded_onboarding`), after a history of finished runs over two
workflow versions on past days, for the workflow dashboard (`seeded_history`), and the Improve tab's benchmark tasks,
experiments and scorers (`seeded_improve`). The project's tasks are the fake GitHub's
issues of `example/demo`, mirrored at the start. There is no Temporal: a stand-in answers a gate as the run's workflow and worker would
(`SeededTemporal`), ending its step, which resolves its notification, answers the status query with an empty status,
and accepts a start, whose run stays queued (a planning run waits in its interactive step, whose actions `seeded_planning`
takes as the `plan` workflow would, and an AI edit's run of `demo`, whose actions
`seeded_edit` takes as the built-in `edit` workflow would).
"""

import argparse
import asyncio
import os
import shutil
import signal
import socket
import sys
import tempfile
import threading
from contextlib import AbstractAsyncContextManager
from http import HTTPStatus
from pathlib import Path

import httpx
import seeded_edit
import seeded_github
import seeded_improve
import seeded_planning
import seeded_roles
import uvicorn
from fact.core.local_auth import TOKEN_FILE as LOCAL_TOKEN
from fact.core.local_auth import ensure_local_token
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from seeded_demo import PROJECT, PROJECT_YAML, seed, write_home
from seeded_temporal import serving_app
from starlette.types import Receive, Scope, Send


def write_config(config: Path, data_dir: Path, port: int, home: Path | None) -> None:
    """Write the factory's settings at `config`: `demo` its one configured project, its checkout at `home`, else none."""
    text = f"data_dir: {data_dir.as_posix()}\napi:\n  host: 127.0.0.1\n  port: {port}\n"
    if home is not None:
        text += f"projects:\n  - name: {PROJECT}\n    home: example/{PROJECT}\n    path: {home.as_posix()}\n"
    config.write_text(text, encoding="utf-8")


def use_config(config: Path) -> Settings:
    """Make `config` the process's settings (some code reads `get_settings()`), and return them."""
    os.environ[CONFIG_VAR] = str(config)
    reset_settings()
    return Settings()


# The template a seeded API copies (`write_template`): the data folder, the home checkout and the roles' cookies.
TEMPLATE_DATA = "data"
TEMPLATE_HOME = "home"
TEMPLATE_ROLES = "roles.json"
# The seeded API's own route, outside the API's: put the API back to the template (`SeededServer.reset`).
RESET_PATH = "/seeded/reset"
# A request still running when a reset starts has this long to end (a stream is not waited for: its client is gone).
RESET_DRAIN = 10.0
STREAM_PATH = "/api/v1/stream"


def write_template(template: Path, *, bare: bool = False) -> None:
    """Seed the template a seeded API starts from and resets to: its data folder, `demo`'s home and the roles' cookies."""
    home = None if bare else template / TEMPLATE_HOME
    if home is not None:
        write_home(home)
    config = template / "fact.yaml"
    write_config(config, template / TEMPLATE_DATA, 0, home)
    settings = use_config(config)
    ensure_local_token(settings)
    seeded_github.install(PROJECT_YAML)
    cookies = {} if bare else asyncio.run(seed(settings))
    if not bare:
        asyncio.run(seeded_improve.seed_improve(settings))
    seeded_roles.write_roles(template / TEMPLATE_ROLES, cookies)
    config.unlink()


async def _build_routes(app: FastAPI) -> None:
    """
    Build `app`'s routes before it serves, as a running API has.

    FastAPI builds a router's routes at the first request that reaches it, the event loop held meanwhile: about 0.2 s of
    CPU for the whole API. A factory pays it once, but each reset makes a new app, so every scenario's first page paid it
    while its requests waited. A path no route takes reaches every router.
    """
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://seed") as client:
        await client.get("/seeded/no-route")


class SeededServer:
    """
    The ASGI app the seeded API serves: the API on a copy of the template's data folder.

    `POST /seeded/reset` puts it back to the template, for each Playwright scenario (`web/e2e/fixtures.ts`): it waits for
    the requests still running, stops the stand-ins acting in the background (a start being recorded, a planning
    session), stops the API, then starts a new one, its stand-ins new, on a fresh copy in a new data folder. Each copy
    gets its own folder, so no file an old connection may still hold is replaced. The home checkout is the template's,
    which nothing writes. The token and the session cookies stay valid: the copy keeps the local token that signs them.
    """

    def __init__(self, template: Path, folder: Path, port: int) -> None:
        self._template = template
        self._folder = folder
        self._port = port
        self._generation = 0
        self._app: FastAPI | None = None
        self._lifespan: AbstractAsyncContextManager[None] | None = None
        self._ready = asyncio.Event()
        self._running = 0  # requests running now, streams left out
        self._idle = asyncio.Event()
        self._idle.set()
        self._lock = asyncio.Lock()

    @property
    def data_dir(self) -> Path:
        return self._folder / f"{TEMPLATE_DATA}-{self._generation}"

    async def start(self) -> None:
        """Start the API on a new copy of the template's data folder."""
        self._generation += 1
        await asyncio.to_thread(shutil.copytree, self._template / TEMPLATE_DATA, self.data_dir)
        home = self._template / TEMPLATE_HOME
        config = self._folder / f"fact-{self._generation}.yaml"
        write_config(config, self.data_dir, self._port, home if home.is_dir() else None)
        settings = use_config(config)
        seeded_github.install(PROJECT_YAML)  # the fake GitHub's issues as seeded
        app = serving_app(settings)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        await _build_routes(app)
        self._app, self._lifespan = app, lifespan
        self._ready.set()

    async def stop(self) -> None:
        """Stop the stand-ins acting in the background, then the API."""
        self._ready.clear()
        await seeded_planning.stop()
        seeded_edit.stop()
        if self._lifespan is not None:
            await self._lifespan.__aexit__(None, None, None)
        self._app, self._lifespan = None, None

    async def reset(self) -> None:
        """Put the API back to the template, once the requests still running have ended."""
        async with self._lock:
            self._ready.clear()
            try:
                await asyncio.wait_for(self._idle.wait(), RESET_DRAIN)
            except TimeoutError:
                msg = f"{self._running} requests still running after {RESET_DRAIN} s"
                raise RuntimeError(msg) from None
            old = self.data_dir
            await self.stop()
            await self.start()
            # an old stream may still hold a file of it: what stays goes with the temporary folder
            await asyncio.to_thread(shutil.rmtree, old, ignore_errors=True)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._serve_lifespan(receive, send)
            return
        if scope["type"] == "http" and scope["path"] == RESET_PATH and scope["method"] == "POST":
            await self.reset()
            await send({"type": "http.response.start", "status": HTTPStatus.NO_CONTENT, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await self._ready.wait()
        app = self._app
        if app is None:  # stopped while this request waited
            msg = "the seeded API has stopped"
            raise RuntimeError(msg)
        if scope["type"] != "http" or scope["path"] == STREAM_PATH:
            await app(scope, receive, send)
            return
        self._running += 1
        self._idle.clear()
        try:
            await app(scope, receive, send)
        finally:
            self._running -= 1
            if self._running == 0:
                self._idle.set()

    async def _serve_lifespan(self, receive: Receive, send: Send) -> None:
        await receive()  # lifespan.startup
        try:
            await self.start()
        except Exception as exc:
            await send({"type": "lifespan.startup.failed", "message": repr(exc)})
            raise
        await send({"type": "lifespan.startup.complete"})
        # what `web/e2e/fixtures.ts` waits for: the socket listens already, so a request queues until uvicorn accepts it
        print(f"{READY} http://127.0.0.1:{self._port}", flush=True)
        await receive()  # lifespan.shutdown
        await self.stop()
        await send({"type": "lifespan.shutdown.complete"})


READY = "seeded API listening on"


def _listen(port: int) -> socket.socket:
    """Bind and listen on `port` (0: one the OS picks, read back from the socket)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":  # as uvicorn binds: restarting on a fixed port does not wait for TIME_WAIT
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(2048)
    return sock


def _exit_on_sigterm(_signum: int, _frame: object) -> None:
    # Uvicorn stops on SIGTERM, then raises the signal again: exit through Python so the temporary folder goes.
    raise SystemExit(0)


def _stop_when_stdin_closes() -> None:
    """Stop as on SIGTERM once stdin closes: the process that started this one ended it, or ended itself."""
    sys.stdin.buffer.read()
    signal.raise_signal(signal.SIGTERM)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--port", type=int, default=8765, help="0: a free port, printed once the API answers")
    parser.add_argument("--token-file", type=Path, help="write the local provider's token here, to sign in with")
    parser.add_argument("--roles-file", type=Path, help="write the session cookies of `vault`'s viewer, member, admin")
    parser.add_argument("--bare", action="store_true", help="seed no project")
    parser.add_argument("--template", type=Path, help="start from this template (`--write-template`), not a new seed")
    parser.add_argument("--write-template", type=Path, help="seed a template into this new folder, then exit")
    parser.add_argument("--stop-on-stdin-close", action="store_true", help="stop once stdin closes")
    args = parser.parse_args()
    if args.write_template is not None:
        args.write_template.mkdir(parents=True)
        write_template(args.write_template, bare=args.bare)
        return
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    if hasattr(signal, "SIGBREAK"):  # Windows: CTRL_BREAK, how `seeded_factory.py` stops it
        signal.signal(signal.SIGBREAK, _exit_on_sigterm)
    if args.stop_on_stdin_close:
        threading.Thread(target=_stop_when_stdin_closes, daemon=True).start()
    with tempfile.TemporaryDirectory(prefix="fact-seeded-api-", ignore_cleanup_errors=True) as tmp:
        template = args.template
        if template is None:
            template = Path(tmp) / "template"
            template.mkdir()
            write_template(template, bare=args.bare)
        if args.token_file is not None:
            token = (template / TEMPLATE_DATA / LOCAL_TOKEN).read_text(encoding="utf-8")
            args.token_file.parent.mkdir(parents=True, exist_ok=True)
            args.token_file.write_text(token, encoding="utf-8")
        if args.roles_file is not None:
            args.roles_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(template / TEMPLATE_ROLES, args.roles_file)
        sock = _listen(args.port)
        server = SeededServer(template, Path(tmp), sock.getsockname()[1])
        config = uvicorn.Config(server, lifespan="on", log_config=None, access_log=False)
        # The server answers once its API has started on the seeded copy, which is what Playwright waits for.
        uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
