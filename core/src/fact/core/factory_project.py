"""
The factory project: `_factory`, the project for the work the factory does for itself (`docs/spec/workflow-sdk.md`).

System names start with `_` (`docs/spec/README.md`): a name a person chooses may not, which `check_chosen_name`
decides for every entry point, so the factory project's name can never be taken and no list of reserved names exists.

Its `.fact/` ships in the factory repository (`factory/.fact/`), so it changes only with the factory: the API
registers it at start, pointing at the checkout it runs from, and the worker loads it from its own pin (an installed runner's, from
that commit fetched), never from a home clone. Its `project.yaml` has no runner pool a person edits: its runs use the factory setting
`factory.runner_pool`, which `as_factory` puts in its config.
"""

from pathlib import Path
from urllib.parse import urlparse

from fact.core.settings import REPO_ROOT, Settings
from fact.core.settings_sections import ProjectRef

SYSTEM_PREFIX = "_"  # what starts the name of each of the system's own entities, and no name a person chooses
FACTORY_PROJECT = f"{SYSTEM_PREFIX}factory"
# the organizations (`fact.core.models.Organization`): the factory's own projects, internal, and every other project
FACTORY_ORGANIZATION = f"{SYSTEM_PREFIX}factory"
DEFAULT_ORGANIZATION = "default"
EDIT_WORKFLOW = (
    "edit"  # the factory's AI edit workflow (`factory/.fact/workflows/edit.py`), its session tasks' workflow
)
ONBOARD_WORKFLOW = "onboard"  # sets up a new project (`docs/spec/onboarding.md`)
# the factory's workflow of a gate's chat (`factory/.fact/workflows/chat.py`), its gate chat tasks' workflow
GATE_CHAT_WORKFLOW = "chat"
FACTORY_DIR = "factory"  # the factory project's home inside the factory repository: it holds `.fact/`
# a project's name: it names a Temporal queue (`wf-<name>`), a folder and a task key; a leading `_` is the system's
PROJECT_NAME = r"^[A-Za-z0-9_][A-Za-z0-9._-]*$"
SYSTEM_NAME_RULE = (
    f"a name may not start with `{SYSTEM_PREFIX}`: names starting with `{SYSTEM_PREFIX}` are the system's"
)


def check_chosen_name(name: str) -> str:
    """Return `name`, a name a person chooses (a project); `ValueError` when it starts with `_`, the system's mark."""
    if name.startswith(SYSTEM_PREFIX):
        msg = f"{SYSTEM_NAME_RULE} ({name!r})"
        raise ValueError(msg)
    return name


def factory_root(root: Path = REPO_ROOT) -> Path:
    """Return the factory project's folder (the one holding its `.fact/`) in the factory checkout at `root`."""
    return root / FACTORY_DIR


def is_factory(name: str) -> bool:
    return name == FACTORY_PROJECT


def factory_home(settings: Settings) -> str:
    """Return the factory repository as `owner/repo`, from `upgrade.repository` (its clone URL)."""
    path = urlparse(settings.upgrade.repository).path or settings.upgrade.repository
    path = path.split(":")[-1].strip("/").removesuffix(".git")  # an scp-like `git@github.com:owner/repo.git` too
    return "/".join(path.split("/")[-2:])


def factory_ref(settings: Settings, root: Path = REPO_ROOT) -> ProjectRef:
    """Return the factory project's registry entry: its home is the factory repository, its path the checkout's."""
    return ProjectRef(name=FACTORY_PROJECT, home=factory_home(settings), path=factory_root(root))
