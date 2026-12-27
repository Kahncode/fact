"""
Check a built `api` image (`docker/api.Dockerfile`), or with `--demo` a built `demo` image (`docker/demo.Dockerfile`).

The `api` image's check covers its betterleaks, migrations, `/health`, the UI and its brand images.

Its migrations run on SQLite, and it serves `/health`, the UI's index and its brand images: the logomark's mask
(`scripts/pencil_masks.py`) as a WebP and the favicon as a PNG, both in git LFS: not the pointer a checkout without LFS
holds (the image's `lfs` stage fetches them).

The `demo` image serves a tiny bundle, written by the image's own code into a Docker volume and mounted read only at
`/bundle`, with no variable set: `/health` answers, `/api/v1/version` names the demo's project, `/` redirects to it,
where the UI is served, and a POST is refused (405).

CI's `images` job runs it after `docker build`: `uv run python scripts/image_smoke.py [--demo] <image>`. It starts the
`api` image as Railway does (`FACT_ENV=production`), with no database URL, so the factory DB is SQLite in the
container's `/data`.
"""

import argparse
import http.client
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http import HTTPStatus

PORT = 18000
WAIT_S = 90.0
CONTAINER = "fact-image-smoke"
BUNDLE_VOLUME = "fact-image-smoke-bundle"
DEMO_PROJECT = "smoke"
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


def request(method: str, path: str) -> tuple[int, str]:
    """Return the status and the `Location` header, following no redirect."""
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.headers.get("location", "")
    finally:
        connection.close()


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


# A bundle as `fact.api.demo.bundle` lays one out, written by the image's own code: a migrated database holding one
# public project, the manifest and the project's `.fact/project.yaml`.
BUNDLE = """
import sys
from datetime import UTC, datetime
from pathlib import Path
from fact.api.demo.bundle import DATABASE, HOME, Manifest, write_manifest
from fact.core import migrate
from fact.core.enums import ProjectVisibility
from fact.core.models import Project
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session

bundle, name = Path("/bundle"), sys.argv[1]
database = (bundle / DATABASE).as_posix()
migrate.upgrade(URL.create("sqlite+aiosqlite", database=database))
engine = create_engine(URL.create("sqlite", database=database))
with Session(engine) as session, session.begin():
    session.add(Project(name=name, home_repo="example/smoke", visibility=ProjectVisibility.PUBLIC))
engine.dispose()
(bundle / HOME / ".fact").mkdir(parents=True)
config = f'name: {name}\\nfact: ">=0.0.0"\\nrepositories:\\n  - full_name: example/smoke\\n    role: factory\\n'
(bundle / HOME / ".fact" / "project.yaml").write_text(config, encoding="utf-8")
write_manifest(bundle, Manifest(project=name, at=datetime(2026, 1, 1, tzinfo=UTC)))
"""


def check_demo(image: str) -> None:
    volume = f"{BUNDLE_VOLUME}:/bundle"
    written = docker("run", "--rm", "--volume", volume, image, "python", "-c", BUNDLE, DEMO_PROJECT, check=False)
    if written.returncode != 0:
        msg = f"the demo bundle could not be written:\n{written.stdout}{written.stderr}"
        raise RuntimeError(msg)
    publish = f"127.0.0.1:{PORT}:8000"
    docker("run", "--detach", "--name", CONTAINER, "--publish", publish, "--volume", f"{volume}:ro", image)
    wait_healthy()
    status, body = get("/api/v1/version")
    demo = json.loads(body).get("demo") if status == HTTPStatus.OK else None
    if not demo or demo.get("project") != DEMO_PROJECT:
        msg = f"/api/v1/version answered {status} without the demo's project"
        raise RuntimeError(msg)
    project = f"/projects/{DEMO_PROJECT}"
    status, location = request("GET", "/")
    if status != HTTPStatus.TEMPORARY_REDIRECT or location != project:
        msg = f"/ answered {status} to {location!r}, not a redirect to {project}"
        raise RuntimeError(msg)
    status, body = get(project)
    if status != HTTPStatus.OK or b'<div id="root">' not in body:
        msg = f"{project} answered {status} without the UI's index.html"
        raise RuntimeError(msg)
    status, _ = request("POST", f"/api/v1/projects/{DEMO_PROJECT}/pause")
    if status != HTTPStatus.METHOD_NOT_ALLOWED:
        msg = f"a POST answered {status}, not 405"
        raise RuntimeError(msg)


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
    parser.add_argument("--demo", action="store_true", help="the image is a `demo` image")
    args = parser.parse_args()
    try:
        (check_demo if args.demo else check)(args.image)
    except RuntimeError as exc:
        logs = docker("logs", CONTAINER, check=False)
        print(logs.stdout, logs.stderr, sep="\n", file=sys.stderr)
        sys.exit(f"image_smoke: {exc}")
    finally:
        docker("rm", "--force", CONTAINER, check=False)
        docker("volume", "rm", "--force", BUNDLE_VOLUME, check=False)
    if args.demo:
        print(f"{args.image}: /health, the demo's version, its redirect, the UI and read-only ok")
    else:
        print(f"{args.image}: betterleaks, migrations, /health, the UI and its brand images ok")


if __name__ == "__main__":
    main()
