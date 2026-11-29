"""
GitHub as the seeded API's GitHub App sees it (`scripts/seeded_api.py`): a few repositories of `example`, in memory.

The App is a real `GitHubApp` with a throwaway key over an `httpx.MockTransport`, so onboarding runs the API's own
code: `example/demo` is the seeded project's home, `example/shop` can be registered, `example/no-config` has no
`.fact/project.yaml` and `example/broken` an invalid one.
"""

from datetime import UTC, datetime, timedelta

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.core.github import GitHubApp
from fact.core.github import app as github_app

OWNER = "example"
INSTALLATION = {"id": 1, "account": {"login": OWNER}}
APP = {"id": 1, "slug": "fact-seeded", "name": "fact (seeded)"}
SHOP_YAML = f"""name: shop
fact: ">=0.0.0"
repositories:
  - full_name: {OWNER}/shop
    role: app
task_source:
  kind: github
  repo: {OWNER}/shop
workflows:
  default: standard
"""


def _project_files(demo_yaml: str) -> dict[str, str | None]:
    """Each repository the App reaches, with its `.fact/project.yaml` (None: it has none)."""
    return {
        f"{OWNER}/demo": demo_yaml,
        f"{OWNER}/shop": SHOP_YAML,
        f"{OWNER}/no-config": None,
        f"{OWNER}/broken": "name: [broken\n",
    }


def _private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return pem.decode()


def _not_found() -> httpx.Response:
    return httpx.Response(404, json={"message": "Not Found"})


def _app_answer(path: str, files: dict[str, str | None]) -> httpx.Response | None:
    """Answer the App-level routes: the App, its installation, a token, the repositories it reaches."""
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    answers = {
        "/app": (200, APP),
        "/app/installations": (200, [INSTALLATION]),
        "/app/installations/1/access_tokens": (201, {"token": "seeded-token", "expires_at": expires}),
        "/installation/repositories": (200, {"repositories": [{"full_name": name} for name in files]}),
    }
    if path not in answers:
        return None
    status, body = answers[path]
    return httpx.Response(status, json=body)


def _handler(files: dict[str, str | None]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if (answer := _app_answer(path, files)) is not None:
            return answer
        repo = next((name for name in files if path.startswith(f"/repos/{name}/")), None)
        if repo is None:
            return _not_found()
        if path == f"/repos/{repo}/installation":
            return httpx.Response(200, json=INSTALLATION)
        text = files[repo] if path == f"/repos/{repo}/contents/.fact/project.yaml" else None
        return _not_found() if text is None else httpx.Response(200, text=text)

    return httpx.MockTransport(handle)


def install(demo_yaml: str) -> None:
    """Make every `github_app.shared_app(...)` of this process the seeded App."""
    app = GitHubApp(
        APP["id"], _private_key(), api_url="https://github.seeded", transport=_handler(_project_files(demo_yaml))
    )
    github_app.shared_app = lambda _settings=None: app
