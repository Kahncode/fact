"""
Check a built `api` image (`docker/api.Dockerfile`).

The check covers its betterleaks, migrations, `/health`, the UI and its brand images.

Its migrations run on SQLite, and it serves `/health`, the UI's index and its brand images: the logomark's mask
(`scripts/pencil_masks.py`) as a WebP and the favicon as a PNG, both in git LFS: not the pointer a checkout without LFS
holds (the image's `lfs` stage fetches them).

CI's `images` job runs it after `docker build`: `uv run python scripts/image_smoke.py <image>`. It starts the
`api` image as Railway does (`FACT_ENV=production`), with no database URL, so the factory DB is SQLite in the
container's `/data`.
"""

import argparse
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http import HTTPStatus

PORT = 18000
WAIT_S = 90.0
CONTAINER = "fact-image-smoke"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
WEBP_SIGNATURE = (b"RIFF", b"WEBP")  # bytes 0-4 and 8-12 of a WebP file
LOGOMARK_MASK = "/brand/pencil/logomark-line.webp"  # what the header draws the logomark from; in git LFS too
FAVICON = "/brand/avatar.png"  # in git LFS: the `lfs` stage fetched it when the checkout had its pointer


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)  # noqa: S603, S607


def get(path: str) -> tuple[int, bytes]:
    url = f"http://127.0.0.1:{PORT}{path}"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def wait_healthy() -> None:
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        try:
            if get("/health")[0] == HTTPStatus.OK:
                return
        except OSError:
            pass  # not listening yet
        time.sleep(1)
    msg = f"/health did not answer 200 within {WAIT_S:.0f} s"
    raise RuntimeError(msg)


# The scanner the image installed at build (`fact.core.betterleaks.PREINSTALLED`), found without downloading, finds a token
BETTERLEAKS = """
from pathlib import Path
from fact.core import betterleaks, secrets
path = betterleaks.binary(betterleaks.host_platform(), Path("/nonexistent"))
assert path.is_relative_to(betterleaks.PREINSTALLED), path
secrets._binary = lambda: path
token = "ghp_" + "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7"
assert secrets.scrub("token " + token, {}).text == "token " + secrets.MARKER
"""


def check(image: str) -> None:
    scan = docker("run", "--rm", image, "python", "-c", BETTERLEAKS, check=False)
    if scan.returncode != 0:
        msg = f"the image's betterleaks does not scan:\n{scan.stdout}{scan.stderr}"
        raise RuntimeError(msg)
    migrate = docker("run", "--rm", image, "python", "-m", "fact.core.migrate", check=False)
    if migrate.returncode != 0:
        msg = f"migrations failed:\n{migrate.stdout}{migrate.stderr}"
        raise RuntimeError(msg)
    docker("run", "--detach", "--name", CONTAINER, "--publish", f"127.0.0.1:{PORT}:8000", image)
    wait_healthy()
    status, body = get("/")
    if status != HTTPStatus.OK or b'<div id="root">' not in body:
        msg = f"/ answered {status} without the UI's index.html"
        raise RuntimeError(msg)
    status, body = get("/projects/fact/tasks")  # a UI route: the single-page app's index too
    if status != HTTPStatus.OK or b'<div id="root">' not in body:
        msg = f"a UI path answered {status} without the UI's index.html"
        raise RuntimeError(msg)
    status, body = get(LOGOMARK_MASK)
    if status != HTTPStatus.OK or (body[:4], body[8:12]) != WEBP_SIGNATURE:
        msg = f"{LOGOMARK_MASK} answered {status} without a WebP"
        raise RuntimeError(msg)
    status, body = get(FAVICON)
    if status != HTTPStatus.OK or not body.startswith(PNG_SIGNATURE):
        msg = f"{FAVICON} answered {status} without a PNG (an LFS pointer?)"
        raise RuntimeError(msg)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="the image to check, such as fact-api:ci")
    args = parser.parse_args()
    try:
        check(args.image)
    except RuntimeError as exc:
        logs = docker("logs", CONTAINER, check=False)
        print(logs.stdout, logs.stderr, sep="\n", file=sys.stderr)
        sys.exit(f"image_smoke: {exc}")
    finally:
        docker("rm", "--force", CONTAINER, check=False)
    print(f"{args.image}: betterleaks, migrations, /health, the UI and its brand images ok")


if __name__ == "__main__":
    main()
