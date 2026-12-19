"""
What every sandbox image must hold, checked once a project's image is built.

`docs/spec/sandboxes.md`, A project's own image: `git`, `git-lfs`, the CLI of each harness fact ships that the project's
workflows run in it, the user `fact` (uid 1000) and a `/workspace` it can write, as `fact.core.sandbox_contract` declares
them (the SDK API snapshot holds that declaration, so a requirement added moves fact's version).

The check is one throwaway container of the image, as uid 1000 with no network, running a POSIX shell script that prints
each requirement it lacks. An image without `sh` lacks everything the script would look for, and is told so. A harness of
the project's own (`harness(command=[...])`) is its own to install, so its program is not looked for.
"""

from collections.abc import Collection, Iterable

from fact.core.harness_spec import FACT_HARNESS, Harness
from fact.core.sandbox_contract import (
    HARNESS_CLIS,
    PROGRAMS,
    SANDBOX_UID,
    SANDBOX_USER,
    STOCK_ARG,
    WORKSPACE,
    user_requirement,
    workspace_requirement,
)
from fact.worker.sandboxes import SandboxBuild, SandboxError, docker

MISSING = "missing: "  # the prefix of each line the script prints
_SCRIPT = "\n".join(
    [
        *(f'{check} >/dev/null 2>&1 || echo "{MISSING}{name}"' for name, check in PROGRAMS.items()),
        f'for cli in "$@"; do command -v "$cli" >/dev/null 2>&1 || echo "{MISSING}the $cli CLI on PATH"; done',
        f'[ "$(id -un 2>/dev/null)" = {SANDBOX_USER} ] || echo "{MISSING}{user_requirement()}"',
        f'[ -d {WORKSPACE} ] && [ -w {WORKSPACE} ] || echo "{MISSING}{workspace_requirement()}"',
        "exit 0",
    ]
)
NO_SHELL = (126, 127)  # `docker run` when the image has no `sh` to start
NO_SHELL_MISSING = (
    f"a POSIX shell (`sh`), so nothing else could be checked: {', '.join(PROGRAMS)}, the harnesses' CLIs, "
    f"{user_requirement()} and {workspace_requirement()}"
)
RECOMMENDATION = (
    f"build it on fact's stock image, which has all of it: start its Dockerfile with `ARG {STOCK_ARG}` and "
    f"`FROM ${{{STOCK_ARG}}}`, then add only what the project needs"
)


def harness_clis(harnesses: Iterable[Harness]) -> frozenset[str]:
    """Return the CLIs the harnesses fact ships among `harnesses` run in the sandbox (`claude` for Claude Code)."""
    return frozenset(
        cli
        for harness in harnesses
        if harness.command[0] == FACT_HARNESS
        and len(harness.command) > 1
        and (cli := HARNESS_CLIS.get(harness.command[1]))
    )


async def missing_requirements(build: SandboxBuild, clis: Collection[str]) -> list[str]:
    """Return each requirement the image of `build` lacks, `clis` its harnesses' CLIs; raise `SandboxError` if unsure."""
    args = [
        "run",
        "--rm",
        "--network",
        "none",
        "--user",
        str(SANDBOX_UID),
        "--entrypoint",
        "sh",
        build.tag,
        "-c",
        _SCRIPT,
    ]
    code, lines = await docker([*args, "sh", *sorted(clis)], build.folder)
    if code in NO_SHELL:
        return [NO_SHELL_MISSING]
    if code != 0:
        detail = "\n".join(lines[-20:])
        msg = f"project {build.owner}: sandbox {build.name!r} could not be checked (exit {code}): {detail}"
        raise SandboxError(msg, build.name)
    return [line.removeprefix(MISSING).strip() for line in lines if line.startswith(MISSING)]


def requirements_message(build: SandboxBuild, missing: Collection[str]) -> str:
    """Return the refusal of an image lacking `missing`, naming each and recommending the stock image."""
    return (
        f"project {build.owner}: sandbox {build.name!r} lacks what fact needs in a sandbox: {'; '.join(missing)}. "
        f"Add each to .fact/sandboxes/{build.name}/Dockerfile, or {RECOMMENDATION}"
    )
