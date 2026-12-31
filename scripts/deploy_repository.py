"""What the deploy scripts read of fact's repository: git in this clone, GitHub's API (`GITHUB_TOKEN`)."""

import json
import os
import subprocess
import urllib.request
from typing import Any


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603, S607


def download(path: str) -> bytes:
    """Return the body of GitHub's answer to `GET /repos/<this repository>/<path>`."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    # never sent on to where GitHub redirects: an artifact's storage is another host, which refuses a second credential
    request.add_unredirected_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return response.read()


def start_workflow(workflow: str, inputs: dict[str, str]) -> None:
    """Start `workflow`, a file of `.github/workflows/`, from `main` with `inputs` (`GITHUB_TOKEN` with `actions: write`)."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/{workflow}/dispatches"
    headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"}
    body = json.dumps({"ref": "main", "inputs": inputs}).encode()
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=30):
        pass


def github(path: str) -> Any:  # noqa: ANN401 - GitHub's JSON, an object or a list
    """Return GitHub's JSON answer to `GET /repos/<this repository>/<path>`."""
    return json.loads(download(path))
