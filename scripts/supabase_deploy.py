"""
Set Supabase Auth's six sign-in emails to a commit's: the last step of every deploy (`docs/spec/hosting.md`).

    uv run --no-project python scripts/supabase_deploy.py <commit>

It reads the emails `scripts/supabase_emails.py` committed in `deploy/supabase/emails/` from the commit itself
(`git show`), never from the checkout, which can be another commit. A commit from before `subjects.json` existed has
nothing to send. Then it reads the project's Auth configuration from Supabase's Management API, sends a `PATCH` with
only the fields that differ (none when none does), and reads them again to check each one holds.

Needs `SUPABASE_ACCESS_TOKEN` (a scoped access token) and `SUPABASE_PROJECT_REF` (`docs/guides/deploy-accounts.md`).
It never prints an answer's body: the Auth configuration holds the SMTP password. Standard library only: the `Deploy`
workflow runs it with `uv run --no-project`.
"""

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from http import HTTPStatus

API_URL = "https://api.supabase.com"
EMAILS = "deploy/supabase/emails"
SUBJECTS = f"{EMAILS}/subjects.json"
TOKEN = "SUPABASE_ACCESS_TOKEN"  # noqa: S105 - the variable's name
PROJECT_REF = "SUPABASE_PROJECT_REF"
DOCS = "docs/guides/deploy-accounts.md"
USER_AGENT = "fact-deploy"
TIMEOUT_SECONDS = 30
REF = re.compile(r"[a-z0-9]+")


class RefusedError(Exception):
    """A step that failed, with what to do: the one line printed."""


def show(commit: str, path: str) -> str:
    """Return the file at `path` in `commit`, as committed."""
    command = ["git", "show", f"{commit}:{path}"]
    return subprocess.run(command, capture_output=True, encoding="utf-8", check=True).stdout  # noqa: S603


def committed_fields(commit: str) -> dict[str, str] | None:
    """Return the twelve Auth fields `commit` sets, subject and HTML of each email; None when it has no subjects file."""
    command = ["git", "ls-tree", "--name-only", commit, "--", SUBJECTS]
    if not subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip():  # noqa: S603
        return None
    fields = {}
    for name, email in json.loads(show(commit, SUBJECTS)).items():
        fields[f"mailer_subjects_{name}"] = email["subject"]
        fields[f"mailer_templates_{name}_content"] = show(commit, f"{EMAILS}/{email['html']}")
    return fields


def advice(method: str, status: int) -> str:
    """Return what a refusal of `method` with `status` means, and what to do."""
    if status in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
        return (
            f"Supabase refused {method} with HTTP {status}: the access token expired or lacks a permission. "
            f"Create a new one and replace the {TOKEN} secret ({DOCS})."
        )
    if status == HTTPStatus.NOT_FOUND:
        return f"Supabase answered {method} with HTTP 404: check {PROJECT_REF} names the project ({DOCS})."
    return f"Supabase refused {method} with HTTP {status}: run the deploy again; if it fails again, see {DOCS}."


class AuthConfig:
    """The Auth configuration of one Supabase project, through the Management API."""

    def __init__(self, token: str, project_ref: str, api_url: str = API_URL) -> None:
        self.url = f"{api_url}/v1/projects/{project_ref}/config/auth"
        self.token = token

    def call(self, method: str, body: dict[str, str] | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.token}", "User-Agent": USER_AGENT, "Accept": "application/json"}
        data = None if body is None else json.dumps(body).encode()
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.url, data=data, headers=headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                return json.load(response)
        except urllib.error.HTTPError as error:
            error.close()  # its body is never read: it may hold the configuration
            raise RefusedError(advice(method, error.code)) from None
        except (urllib.error.URLError, TimeoutError) as error:
            reason = getattr(error, "reason", error)
            message = f"Supabase could not be reached for {method} ({reason}): run the deploy again"
            raise RefusedError(message) from None


def differing(wanted: Mapping[str, str], current: Mapping[str, object]) -> dict[str, str]:
    return {field: value for field, value in wanted.items() if current.get(field) != value}


def apply(wanted: dict[str, str], config: AuthConfig) -> str:
    """Send the fields of `wanted` that differ from Supabase's, check they hold; return what was done."""
    changed = differing(wanted, config.call("GET"))
    if not changed:
        return "Supabase already has these emails; nothing sent"
    config.call("PATCH", changed)
    if still := sorted(differing(wanted, config.call("GET"))):
        msg = f"Supabase still differs after the update: {', '.join(still)}; run the deploy again"
        raise RefusedError(msg)
    return f"set {', '.join(sorted(changed))}"


def send_emails(commit: str, environ: Mapping[str, str] = os.environ, api_url: str = API_URL) -> int:
    """Set Supabase's sign-in emails to those of `commit`; an exit code."""
    wanted = committed_fields(commit)
    if wanted is None:
        print(f"supabase_deploy: {commit} has no {SUBJECTS}; no email to send")
        return 0
    missing = [name for name in (TOKEN, PROJECT_REF) if not environ.get(name)]
    if missing:
        print(f"supabase_deploy: {' and '.join(missing)} not set: see {DOCS}", file=sys.stderr)
        return 1
    if not REF.fullmatch(environ[PROJECT_REF]):
        print(
            f"supabase_deploy: {PROJECT_REF} is not a project ref (lowercase letters and digits): see {DOCS}",
            file=sys.stderr,
        )
        return 1
    try:
        done = apply(wanted, AuthConfig(environ[TOKEN], environ[PROJECT_REF], api_url))
    except RefusedError as refused:
        print(f"supabase_deploy: {refused}", file=sys.stderr)
        return 1
    print(f"supabase_deploy: sign-in emails of {commit}: {done}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:  # noqa: PLR2004 - the script and its one argument
        sys.exit(__doc__)
    sys.exit(send_emails(sys.argv[1]))
