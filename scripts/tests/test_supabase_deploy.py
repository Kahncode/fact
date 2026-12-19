"""
scripts/supabase_deploy.py sets Supabase's sign-in emails to the deployed commit's, sending only what differs.

Supabase's Management API is a stateful fake on localhost; the emails come from a real repository's commits.
"""

import importlib.util
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
TOKEN = "sbp_token_for_tests"  # noqa: S105 - made up
REF = "abcdefghijklmnopqrst"
SMTP_SECRET = "smtp_secret_for_tests"  # noqa: S105 - made up


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("supabase_deploy", SCRIPTS / "supabase_deploy.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


supabase_deploy = load_script()


class FakeSupabase(BaseHTTPRequestHandler):
    """`GET` and `PATCH` of one project's Auth config; `refuse` answers every call with that status instead."""

    config: dict[str, str]
    calls: list[tuple[str, dict | None]]
    refuse: int | None = None
    ignore_patch = False

    def _answer(self, body: dict | None) -> None:
        assert self.path == f"/v1/projects/{REF}/config/auth"
        assert self.headers["Authorization"] == f"Bearer {TOKEN}"
        assert self.headers["User-Agent"] == "fact-deploy"
        self.calls.append((self.command, body))
        status = self.refuse or HTTPStatus.OK
        data = json.dumps({**self.config, "smtp_pass": SMTP_SECRET}).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._answer(None)

    def do_PATCH(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.ignore_patch and not self.refuse:
            self.config.update(body)
        self._answer(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - http.server's signature
        pass


@pytest.fixture
def supabase() -> Iterator[tuple[str, type[FakeSupabase]]]:
    handler = type("Handler", (FakeSupabase,), {"config": {}, "calls": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", handler
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def git(path: Path, *args: str) -> str:
    command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
    return subprocess.run(command, cwd=path, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603


def commit(path: Path, subjects: dict[str, str] | None) -> str:
    """Commit the emails named in `subjects` (an HTML file each, its subject in its words), or none."""
    folder = path / supabase_deploy.EMAILS
    folder.mkdir(parents=True, exist_ok=True)
    if subjects is not None:
        listing = {name: {"subject": subject, "html": f"{name}.html"} for name, subject in subjects.items()}
        (folder / "subjects.json").write_text(json.dumps(listing), encoding="utf-8")
        for name, subject in subjects.items():
            (folder / f"{name}.html").write_text(f"<p>{subject} é</p>\n", encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-q", "--allow-empty", "-m", "c")
    return git(path, "rev-parse", "HEAD")


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "repo ü"
    path.mkdir()
    git(path, "init", "-q")
    monkeypatch.chdir(path)
    return path


ENVIRON = {"SUPABASE_ACCESS_TOKEN": TOKEN, "SUPABASE_PROJECT_REF": REF}


def test_sends_the_deployed_commits_fields_that_differ_and_nothing_once_they_match(
    repository: Path, supabase: tuple[str, type[FakeSupabase]]
) -> None:
    url, handler = supabase
    deployed = commit(repository, {"invite": "Invited", "recovery": "No password"})
    commit(repository, {"invite": "Invited again", "recovery": "No password"})  # the checkout is a later commit
    handler.config.update(mailer_subjects_recovery="No password", mailer_templates_recovery_content="old")
    assert supabase_deploy.send_emails(deployed, ENVIRON, url) == 0
    patches = [body for method, body in handler.calls if method == "PATCH"]
    assert patches == [
        {
            "mailer_subjects_invite": "Invited",
            "mailer_templates_invite_content": "<p>Invited é</p>\n",
            "mailer_templates_recovery_content": "<p>No password é</p>\n",
        }
    ]
    handler.calls.clear()
    assert supabase_deploy.send_emails(deployed, ENVIRON, url) == 0
    assert [method for method, _body in handler.calls] == ["GET"]


def test_a_commit_without_the_subjects_file_sends_nothing(
    repository: Path, supabase: tuple[str, type[FakeSupabase]]
) -> None:
    url, handler = supabase
    assert supabase_deploy.send_emails(commit(repository, None), {}, url) == 0
    assert handler.calls == []


@pytest.mark.parametrize("missing", ["SUPABASE_ACCESS_TOKEN", "SUPABASE_PROJECT_REF"])
def test_a_missing_value_fails_naming_it(
    repository: Path, supabase: tuple[str, type[FakeSupabase]], capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    url, handler = supabase
    environ = {name: value for name, value in ENVIRON.items() if name != missing}
    assert supabase_deploy.send_emails(commit(repository, {"invite": "Invited"}), environ, url) == 1
    error = capsys.readouterr().err
    assert missing in error
    assert "docs/guides/deploy-accounts.md" in error
    assert handler.calls == []


@pytest.mark.parametrize(
    ("refuse", "ignore_patch", "expected"),
    [
        (HTTPStatus.UNAUTHORIZED, False, "replace the SUPABASE_ACCESS_TOKEN secret"),
        (HTTPStatus.FORBIDDEN, False, "replace the SUPABASE_ACCESS_TOKEN secret"),
        (HTTPStatus.INTERNAL_SERVER_ERROR, False, "HTTP 500"),
        (None, True, "still differs after the update: mailer_subjects_invite"),
    ],
)
def test_a_refusal_or_a_field_still_differing_fails_without_the_token_or_the_answer(  # noqa: PLR0913 - three fixtures and the case
    repository: Path,
    supabase: tuple[str, type[FakeSupabase]],
    capsys: pytest.CaptureFixture[str],
    *,
    refuse: int | None,
    ignore_patch: bool,
    expected: str,
) -> None:
    url, handler = supabase
    handler.refuse = refuse
    handler.ignore_patch = ignore_patch
    assert supabase_deploy.send_emails(commit(repository, {"invite": "Invited"}), ENVIRON, url) == 1
    output = capsys.readouterr()
    assert expected in output.err
    assert all(secret not in output.out + output.err for secret in (TOKEN, SMTP_SECRET))
