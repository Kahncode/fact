"""
The sandbox contract: what fact gives a project's sandbox image and what it requires of it, declared once.

`docs/spec/sandboxes.md`, A project's own image. fact passes a project's Dockerfile the build arguments of
`BUILD_ARGS` (`FACT_STOCK_IMAGE`, the stock image's tag, when it declares it: `fact.worker.sandboxes.build_args`,
`fact.worker.sandbox_bake`), and refuses an image lacking a program of `PROGRAMS`, the CLI of a harness fact ships
(`HARNESS_CLIS`) that its workflows run in it, the user `SANDBOX_USER` with uid `SANDBOX_UID`, or a `WORKSPACE` that user
can write (`fact.worker.sandbox_needs`, which builds its check from these).

Part of fact's version: `fact.sdk.api_snapshot` holds `contract()`. A build argument added or a requirement dropped is
compatible and moves the patch; a build argument removed or renamed, or a requirement added, breaks a project's image
and moves the minor before 1.0.
"""

STOCK_ARG = "FACT_STOCK_IMAGE"  # the build argument a project's image takes the stock image's tag from
BUILD_ARGS: dict[str, str] = {STOCK_ARG: "the tag of fact's stock image, for a Dockerfile that builds on it"}
# each program an image must have, and the POSIX shell command that succeeds when it does
PROGRAMS: dict[str, str] = {"git": "command -v git", "git-lfs": "git lfs version"}
# each harness fact ships, and its CLI
HARNESS_CLIS: dict[str, str] = {"claude-code": "claude", "codex": "codex", "pi": "pi"}
# and its name in what a person reads
HARNESS_NAMES: dict[str, str] = {"claude-code": "Claude Code", "codex": "Codex", "pi": "Pi"}
SANDBOX_USER = "fact"  # the user every run's container runs as
SANDBOX_UID = 1000
WORKSPACE = "/workspace"  # the folder the user must be able to write


def user_requirement() -> str:
    return f"the user {SANDBOX_USER} (uid {SANDBOX_UID})"


def workspace_requirement() -> str:
    return f"a {WORKSPACE} the user {SANDBOX_USER} can write"


def requirements() -> list[str]:
    """Every requirement of a project's image, one line each: the snapshot compares them as a set."""
    return [
        *(f"the program {name}" for name in PROGRAMS),
        *(f"the {cli} CLI on PATH, when the {harness} harness runs in it" for harness, cli in HARNESS_CLIS.items()),
        user_requirement(),
        workspace_requirement(),
    ]


def contract() -> dict[str, list[str]]:
    """Return the contract as the SDK API snapshot holds it: the build arguments' names and the image's requirements."""
    return {"build_args": sorted(BUILD_ARGS), "image_requires": sorted(requirements())}
