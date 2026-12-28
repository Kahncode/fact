"""
Whether the `fact` installed on this machine is the factory's version (`fact runner update` makes it so).

`outdated` is what `join`, `configure` and `status` say when it is not. It never fails them: an API that does not answer
says nothing here, and a `fact` run from a checkout has no version to compare.
"""

import json
from importlib.metadata import distribution

import httpx
import typer
from fact.cli.api_follow import VERSION_PATH
from fact.core.runner_home_files import Home, HomeError

CHECK_TIMEOUT_S = 5.0
TRANSPORT: httpx.BaseTransport | None = None  # tests put a stand-in API here


def own_commit() -> str | None:
    """Return the commit this `fact` was installed at from git (PEP 610's `direct_url.json`); None from a checkout."""
    record = distribution("fact-cli").read_text("direct_url.json")
    commit = (json.loads(record).get("vcs_info") or {}).get("commit_id") if record else None
    return str(commit) if commit else None


def factory_version(api: str) -> tuple[str, str]:
    """Return the factory's commit and its fact version (`GET /api/v1/version`, public); `HomeError` without them."""
    try:
        with httpx.Client(base_url=api.rstrip("/"), timeout=CHECK_TIMEOUT_S, transport=TRANSPORT) as http:
            response = http.get(VERSION_PATH)
            response.raise_for_status()
            body = response.json()
            return str(body["factory_sha"]), str(body["fact_version"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        msg = f"the API at {api} did not say which version it runs: {exc}"
        raise HomeError(msg) from exc


def outdated(api: str | None) -> str | None:
    """Return what to say when this installed `fact` is not the factory's version; None when it is, or no one knows."""
    own = own_commit()
    if own is None or not api:
        return None
    try:
        sha, version = factory_version(api)
    except HomeError:
        return None
    if sha == own:
        return None
    return f"This `fact` is not the factory's version ({version}, {sha[:12]}): run `fact runner update`."


def warn_outdated(api: str | None) -> None:
    if notice := outdated(api):
        typer.echo(f"{notice}\n", err=True)


def api_url(home: Home) -> str | None:
    """Return the API the home's `fact.yaml` names, if any."""
    return (home.read().get("api") or {}).get("url")
