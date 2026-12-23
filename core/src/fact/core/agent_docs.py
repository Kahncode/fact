"""
fact's docs for agents: the pages, where each is on disk, and its address on a factory (`docs/spec/site.md`, Docs).

They are Markdown files in `agent_docs_pages/`, beside this module, so they ship with fact's code and are those of the
version that runs. `scripts/agent_docs.py` writes them (never edit one there). The API serves them at
`/docs/agents/<version>/` (`fact.api.routers.agent_docs`), and sofact.dev publishes the newest copy (`site/README.md`).

`AgentPage` is the one list of the pages: the API serves and names no other, the UI's prompts link pages only by it
(its values are in the API's schema), and the script writes exactly these.

The `<version>` of an address is `docs_version`: fact's version and a digest of the pages. fact's version alone does not
name them, as commits reach production without moving it, and an address is cached for a year.
"""

import hashlib
from enum import StrEnum
from functools import cache
from pathlib import Path

from fact.core.settings import Settings
from fact.core.version import VERSION

PAGES_DIR = Path(__file__).resolve().parent / "agent_docs_pages"
AGENT_DOCS_PATH = "/docs/agents"  # on every factory's address, and on sofact.dev
INDEX = "index.md"  # what `/docs/agents/<version>/` answers: it links every page
DIGEST_CHARS = 10


class AgentPage(StrEnum):
    """A page of the docs for agents, by its path under `/docs/agents/<version>/`."""

    FACT = "fact.md"
    PROJECT_FOLDER = "project-folder.md"
    CONFIG = "config.md"
    WORKFLOWS = "workflows.md"
    SANDBOXES = "sandboxes.md"
    CHECK = "check.md"
    EXAMPLES = "examples.md"
    SDK = "sdk.md"
    API = "api.md"
    PLANNING = "planning.md"


@cache
def docs_version() -> str:
    """Return what names these pages in their address: `<fact version>-<digest of the pages>`."""
    digest = hashlib.sha256()
    for name in (INDEX, *AgentPage):
        digest.update(f"{name}\n{(PAGES_DIR / name).read_text(encoding='utf-8')}\n".encode())
    return f"{VERSION}-{digest.hexdigest()[:DIGEST_CHARS]}"


def docs_url(settings: Settings) -> str:
    """Return the address of the docs' index on this factory: the UI's, which people and their agents reach."""
    return f"{(settings.ui.url or settings.api_url).rstrip('/')}{AGENT_DOCS_PATH}/{docs_version()}/"
