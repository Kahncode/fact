"""
A project run's control activities hold neither the GitHub App key nor the service token (`docs/spec/hosting.md`).

They use the credentials of the run they act for (`fact.worker.run_scope`).

The first test reads the activities' code: a module that reaches for the App or the factory's credential fails it,
unless `FACTORY_ONLY` says why it may. The second builds a project's version's activities as the control worker does
and finds, in each control activity, no App and no client sending the process's credential.
"""

import ast
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.core.activity_specs import spec_for
from fact.core.github import GitHubApp
from fact.core.settings import Settings
from fact.core.version import VERSION
from fact.worker.activity_workers import activity_name
from fact.worker.loader import ProjectWorkflows
from fact.worker.run_github import ApiGitHub
from fact.worker.run_scope import RunScopedGitHub, RunTokens, run_http
from fact.worker.runners import LocalRunner
from fact.worker.version_activities import ControlCredentials, factory_activities

ACTIVITIES = Path(__file__).parents[1] / "src" / "fact" / "worker" / "activities"
# what reaches the App key or the factory's own credential
FORBIDDEN_NAMES = {"GitHubApp", "shared_app", "from_settings", "auth_headers", "service_token", "api_http"}
FACTORY_ONLY = {
    # the factory project's onboarding (`_factory`): registered for its version alone, the factory's own code
    "onboarding.py": "onboarding is the factory's code, registered only for the factory project's version",
    # a `github` pool's dispatch through the App (`AppGitHubJobs`): the factory project's alone; a project's version
    # dispatches through the API with its run's token (`ApiGitHubJobs`)
    "github_runner.py": "the factory project's dispatch uses the App; a project's asks the API",
}
ONBOARDING = {"detect_home", "seed_home", "activate_project", "repository_setup"}


def _reaches_for_the_factory(tree: ast.AST) -> list[str]:
    """Name each use of the App or the factory's credential, and each task source left to the process's App."""
    found = [
        node.id if isinstance(node, ast.Name) else node.attr
        for node in ast.walk(tree)
        if (isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES)
        or (isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES)
    ]
    found += [
        "source_for without app="
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", getattr(node.func, "attr", None)) == "source_for"
        and not any(keyword.arg == "app" for keyword in node.keywords)
    ]
    return found


@pytest.mark.parametrize("module", sorted(p.name for p in ACTIVITIES.glob("*.py")))
def test_no_activity_reaches_for_the_app_or_the_factorys_credential(module: str) -> None:
    found = _reaches_for_the_factory(ast.parse((ACTIVITIES / module).read_text(encoding="utf-8")))
    if module in FACTORY_ONLY:
        assert found, f"{module} no longer needs its place in FACTORY_ONLY: remove it"
        return
    assert found == [], f"{module} reaches for the factory's credentials: {found}"


def _app() -> GitHubApp:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return GitHubApp(1, pem.decode(), api_url="https://gh.test")


def _held(value: object, depth: int = 2) -> list[object]:
    """Return what an activity instance holds, and what those hold, `depth` levels down."""
    if depth == 0 or not hasattr(value, "__dict__"):
        return []
    found = list(vars(value).values())
    return found + [inner for held in found for inner in _held(held, depth - 1)]


async def test_a_projects_control_activities_get_only_the_run_scoped_credentials(settings: Settings) -> None:
    app = _app()
    project = ProjectWorkflows("acme", "acme/home", "b" * 40, Path("checkout"), VERSION, ())
    async with httpx.AsyncClient() as service, run_http(RunTokens(service, settings.api_url), 5) as scoped:
        tokens = ApiGitHub(scoped, settings.api_url)
        control = ControlCredentials(scoped, RunScopedGitHub(tokens), tokens)
        activities = factory_activities(settings, service, LocalRunner(settings), app, project, control=control)

    names = {activity_name(fn) for fn in activities}
    leaks = {
        activity_name(fn)
        for fn in activities
        if spec_for(activity_name(fn)).zone == "control"
        and any(held is service or isinstance(held, GitHubApp) for held in _held(fn.__self__))
    }
    assert leaks == set()  # the dispatch included: it asks the API with the run's token
    assert {"dispatch_github_runner", "cancel_github_runner"} <= names
    assert not names & ONBOARDING  # the factory's own code is never a project's
