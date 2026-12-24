"""
Projects' names, and the organization that owns every project (`docs/spec/README.md`, `docs/spec/access.md`).

System names start with `_` (`_builtin`, the name fact's built-in workflows' `.fact/` carries): a name a person chooses
may not, which `check_chosen_name` decides for every entry point, so no list of reserved names exists.
"""

SYSTEM_PREFIX = "_"  # what starts the name of each of the system's own entities, and no name a person chooses
DEFAULT_ORGANIZATION = "default"  # the one organization (`fact.core.models.Organization`), owning every project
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
