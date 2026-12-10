"""Write fixture repositories: real git repositories with commits at fixed times."""

from __future__ import annotations

from pathlib import Path

from tare.gitutil import git


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def init(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "--quiet", "--initial-branch=main")
    return root


def commit(root: Path, when: str, files: dict[str, str] | None = None, removed: tuple[str, ...] = ()) -> str:
    """Commit `files` (written) and `removed` (deleted) at `when`, an ISO date and time in UTC."""
    write(root, files or {})
    for name in removed:
        (root / name).unlink()
    git(root, "add", "--all")
    stamp = f"{when}+00:00"
    git(root, "commit", "--quiet", "--allow-empty", "-m", f"change at {when}",
        env={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})  # fmt: skip
    return git(root, "rev-parse", "HEAD").strip()
