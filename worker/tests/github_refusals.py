"""A local bare remote that refuses every push with what GitHub prints, and counts the pushes it got."""

from pathlib import Path

LARGE = "data/big one.bin is 2355.20 MB"
TOO_LARGE = [
    "error: Trace: 3e5b",
    "error: See https://gh.io/lfs for more information.",
    f"error: File {LARGE}; this exceeds GitHub's file size limit of 100.00 MB",
    "error: File b.zip is 120.50 MB; this exceeds GitHub's file size limit of 100.00 MB",
    "error: GH001: Large files detected. You may want to try Git Large File Storage - https://git-lfs.github.com.",
]
# a file GitHub accepts with a warning, also `GH001`, in a push refused for something else
WARNED = [
    "warning: File c.bin is 60.00 MB; this is larger than GitHub's recommended maximum file size of 50.00 MB",
    "warning: GH001: Large files detected. You may want to try Git Large File Storage - https://git-lfs.github.com.",
    "error: GH006: Protected branch update failed",
]


def refuse_pushes(remote: Path, said: list[str]) -> None:
    (remote / "said.txt").write_text("\n".join(said) + "\n", encoding="utf-8", newline="\n")
    hook = remote / "hooks" / "pre-receive"  # runs in the bare repository
    hook.parent.mkdir(exist_ok=True)
    script = "#!/bin/sh\necho push >> pushes.txt\ncat said.txt >&2\nexit 1\n"
    hook.write_text(script, encoding="utf-8", newline="\n")
    hook.chmod(0o755)


def pushes(remote: Path) -> int:
    return len((remote / "pushes.txt").read_text(encoding="utf-8").splitlines())
