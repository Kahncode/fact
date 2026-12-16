"""
Text several prompts share: `.fact/prompts/shared/<name>.md`, put whole where a prompt names `$shared_<name>`.

A rule every session must follow is in its prompt, rather than in a file or a skill the agent may not open. A project
extending a base gets the base's, and replaces one with its own file at the same path, as it does a prompt.
"""

from string import Template

SHARED_PREFIX = "shared_"


def shared_placeholders(template: str) -> list[str]:
    """Return the `shared_<name>` placeholders a prompt names, each once, in order."""
    return [name for name in Template(template).get_identifiers() if name.startswith(SHARED_PREFIX)]


def shared_file(placeholder: str) -> str:
    """Return the path, under the prompts folder (posix), of the text `$<placeholder>` stands for."""
    return f"shared/{placeholder.removeprefix(SHARED_PREFIX)}.md"
