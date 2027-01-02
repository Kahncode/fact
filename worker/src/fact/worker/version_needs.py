"""
What each workflow and scorer of a version needs of a runner pool (`fact.core.harness_needs`), read from its code.

A session needs one of the harnesses it can use: the one it names, or any that `first_usable` lists. A chooser the project
wrote itself states nothing, as only its run knows what it returns. So does a harness no heartbeat can tell of: one of the
project's own that says nothing of what it signs in with, or has several ways to.

`report_needs` sends them with the version's build id to `PUT /api/v1/runner/projects/{project}/version-needs`: before a
new version is served (`version_repositories.admit`), once a new generation makes the versions it started with current
(`runner_start.make_served_current`), and for fact's built-in workflows before theirs is (`builtin_versions.py`).
"""

from collections.abc import Iterable
from urllib.parse import quote

import httpx
from fact.core.api_paths import api_path
from fact.core.harness_needs import HarnessOption, SessionNeed, WorkflowNeeds, harness_key
from fact.core.harness_spec import FACT_HARNESS, Harness, Secret
from fact.sdk.base import FactWorkflow
from fact.sdk.check_harnesses import session_harnesses
from fact.sdk.check_workflows import workflow_name
from fact.sdk.harnesses import PI_PROVIDER_KEYS
from fact.sdk.interactive import Interactive
from fact.sdk.run_machine import FirstUsable, HarnessChooser
from fact.sdk.stages import declarations
from fact.worker.project_version import ProjectWorkflows
from fact.worker.secrets import SHIPPED_SIGN_INS

PI = (FACT_HARNESS, "pi")


def _uses_shipped_sign_ins(harness: Harness) -> bool:
    shipped = harness.command[0] == FACT_HARNESS and harness.name in SHIPPED_SIGN_INS
    return shipped and harness.sign_ins == SHIPPED_SIGN_INS[harness.name]


def _secrets(harness: Harness) -> set[str]:
    return {value.secret for value in harness.environment.values() if isinstance(value, Secret)}


def key_of(harness: Harness) -> str:
    """Return the harness's key (`fact.core.harness_needs.harness_key`), its `HarnessOption`'s when it has one."""
    if _uses_shipped_sign_ins(harness):
        return harness_key(harness.name)
    ways = {way.secret for way in harness.sign_ins if isinstance(way, Secret)}
    return harness_key(harness.name, _secrets(harness) | ways)


def harness_option(harness: Harness) -> HarnessOption | None:
    """Return the harness as a pool is asked for it; None when no heartbeat tells whether a machine has it."""
    secrets, shipped = _secrets(harness), _uses_shipped_sign_ins(harness)
    by_provider = harness.command == PI and bool(secrets & set(PI_PROVIDER_KEYS.values()))  # its provider's key
    signs_in = shipped or by_provider
    if not signs_in and (harness.sign_ins or not secrets):
        return None
    return HarnessOption(
        name=harness.name,
        label=harness.shown_as,
        signs_in=signs_in,
        secrets=tuple(sorted(secrets)),
        own_account=by_provider,
    )


def session_need(harness: Harness | HarnessChooser) -> SessionNeed | None:
    """Return the harnesses a session on `harness` can use; None when it states nothing."""
    if isinstance(harness, FirstUsable):
        options = [harness_option(each) for each in harness.harnesses]
    else:
        options = [harness_option(harness)] if isinstance(harness, Harness) else [None]
    known = [option for option in options if option is not None]
    return tuple(dict.fromkeys(known)) if len(known) == len(options) else None


def workflow_needs(cls: type[FactWorkflow]) -> WorkflowNeeds:
    """Return what the runs of a workflow need, each distinct session once, and what each choice of its chat does."""
    stated = [need for harness in session_harnesses(cls) if (need := session_need(harness)) is not None]
    chat = next((d for d in declarations(cls) if isinstance(d, Interactive) and d.choices), None)
    picked = {name: harness_option(harness) for name, harness in chat.choices.items()} if chat is not None else {}
    return WorkflowNeeds(
        workflow=workflow_name(cls),
        sessions=tuple(dict.fromkeys(stated)),
        choices={name: option for name, option in picked.items() if option is not None},
    )


def needed_secrets(workflows: Iterable[type[FactWorkflow]]) -> set[str]:
    """Return the names of the secrets the workflows' harness values need beside a sign-in, a chat's choices' included."""
    found = [workflow_needs(cls) for cls in workflows]
    options = [o for needs in found for o in [*needs.choices.values(), *(o for need in needs.sessions for o in need)]]
    return {name for option in options for name in option.secrets}


async def report_needs(http: httpx.AsyncClient, api_url: str, version: ProjectWorkflows) -> None:
    """Have the API keep what the version's workflows need; an `httpx.HTTPError` when it did not."""
    body = {
        "version": version.version,
        "built_in": version.built_in,
        "needs": [workflow_needs(cls).model_dump(mode="json") for cls in version.workflows],
    }
    url = api_path(api_url, f"/runner/projects/{quote(version.project, safe='')}/version-needs")
    (await http.put(url, json=body)).raise_for_status()
