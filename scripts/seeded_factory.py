"""
Open a seeded factory by hand, to review every UI state: the seeded API and its own Vite dev server, one command.

`uv run python scripts/seeded_factory.py` starts `scripts/seeded_api.py` on port 8766 (its token written to a temporary
file) and the web UI's Vite dev server on 5175 against it (`FACT_API_URL`), so it runs beside `fact dev`
(8000/5173), the Playwright scenarios (5174, each worker's API on a free port) and the site. Once both answer it prints
and opens the admin's one-time sign-in link on the Vite origin (`/auth/local?code=...`, as `fact dev` gets one); a
private window shows `demo`'s public, read only view. `--bare` passes through: a factory with no project but `_factory`. Ctrl-C stops Vite and the API (SIGTERM,
or CTRL_BREAK on Windows), so the API removes its temporary data folder. Nothing writes in the background: live states
stay as seeded. It never reads or writes the running factory's `data_dir`.
"""

import argparse
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
API_PORT = 8766
WEB_PORT = 5175
API_URL = f"http://127.0.0.1:{API_PORT}"
WEB_URL = f"http://127.0.0.1:{WEB_PORT}"
WINDOWS = sys.platform == "win32"
START_TIMEOUT = 180.0  # seconds: the API seeds before it answers /health
STOP_TIMEOUT = 15.0


def _start(command: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.Popen[bytes]:
    """Start `command` in its own process group, so a stop reaches it and Ctrl-C in this terminal does not twice."""
    if WINDOWS:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP
        return subprocess.Popen(command, cwd=cwd, env=env, creationflags=flags)  # noqa: S603
    return subprocess.Popen(command, cwd=cwd, env=env, start_new_session=True)  # noqa: S603


def _stop(process: subprocess.Popen[bytes]) -> None:
    """Ask `process` (and its group) to stop, as SIGTERM does; kill it if it outlasts `STOP_TIMEOUT`."""
    if process.poll() is not None:
        return
    with contextlib.suppress(OSError):
        if WINDOWS:
            # CTRL_BREAK reaches the whole new process group; Python turns it into SIGBREAK, which seeded_api handles
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            if WINDOWS:
                taskkill = ["taskkill", "/F", "/T", "/PID", str(process.pid)]  # the whole tree: pnpm, then node
                subprocess.run(taskkill, check=False, capture_output=True)  # noqa: S603
            else:
                os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def _wait_for(url: str, processes: list[subprocess.Popen[bytes]]) -> None:
    """Wait until `url` answers, failing if one of `processes` exits first or it takes over `START_TIMEOUT`."""
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            msg = f"a process exited before {url} answered"
            raise RuntimeError(msg)
        with contextlib.suppress(httpx.HTTPError):
            if httpx.get(url, timeout=2).status_code < 500:  # noqa: PLR2004
                return
        time.sleep(0.5)
    msg = f"{url} did not answer within {START_TIMEOUT:.0f} s"
    raise RuntimeError(msg)


def _sign_in_link(token: str) -> str:
    """Return the admin's one-time sign-in link on the Vite origin, as `fact dev` and `e2e/sign-in.setup.ts` get one."""
    response = httpx.post(
        f"{API_URL}/api/v1/auth/local/codes", headers={"Authorization": f"Bearer {token}"}, timeout=10
    )
    response.raise_for_status()
    return f"{WEB_URL}{response.json()['path']}"


def _exit_on_signal(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def _serve(processes: list[subprocess.Popen[bytes]], token_file: Path, *, bare: bool, browser: bool) -> None:
    """Wait for the API and Vite, print and open the sign-in link, then wait until one of them exits."""
    _wait_for(f"{API_URL}/health", processes)
    _wait_for(WEB_URL, processes)
    link = _sign_in_link(token_file.read_text(encoding="utf-8").strip())
    print(f"\nSeeded factory: the UI on {WEB_URL}, the API on {API_URL}.", flush=True)
    print(f"Sign in as the admin (one-time link): {link}", flush=True)
    if not bare:
        print(f"A private window on {WEB_URL}/projects/demo shows demo's public, read-only view.", flush=True)
    print("Ctrl-C stops both.\n", flush=True)
    if browser:
        webbrowser.open(link)
    while all(p.poll() is None for p in processes):
        time.sleep(0.5)
    msg = "a process exited: stopping the seeded factory"
    raise RuntimeError(msg)


def _ignore_signals() -> None:
    """Let a second Ctrl-C (or a stop) not cut the stop short: the API must get to remove its data folder."""
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--bare", action="store_true", help="seed no project: only `_factory`")
    parser.add_argument("--no-browser", action="store_true", help="print the sign-in link without opening it")
    args = parser.parse_args()
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        sys.exit("pnpm is not on PATH: install it to run the web UI's dev server")
    signal.signal(signal.SIGTERM, _exit_on_signal)
    processes: list[subprocess.Popen[bytes]] = []
    failed = False
    with tempfile.TemporaryDirectory(prefix="fact-seeded-factory-", ignore_cleanup_errors=True) as tmp:
        token_file = Path(tmp) / "token"
        api_command = [sys.executable, str(ROOT / "scripts" / "seeded_api.py"), "--port", str(API_PORT)]
        api_command += ["--token-file", str(token_file), *(["--bare"] if args.bare else [])]
        web_command = [pnpm, "exec", "vite", "--host", "127.0.0.1", "--port", str(WEB_PORT), "--strictPort"]
        try:
            processes.append(_start(api_command, ROOT))
            processes.append(_start(web_command, ROOT / "web", {**os.environ, "FACT_API_URL": API_URL}))
            _serve(processes, token_file, bare=args.bare, browser=not args.no_browser)
        except KeyboardInterrupt:
            pass
        except (RuntimeError, httpx.HTTPError) as error:
            print(f"seeded factory: {error}", file=sys.stderr, flush=True)
            failed = True
        finally:
            _ignore_signals()
            for process in reversed(processes):
                _stop(process)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
