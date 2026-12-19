"""
The push's write token: only in the push commands' environment, redacted from their output, never prompted for.
"""

# ruff: noqa: F811 - fixtures imported from git_push_env by name
from pathlib import Path

from fact.worker.git_push import push_branch
from fact.worker.git_token import auth_header, push_config, redactor
from git_push_env import (
    BRANCH,
    SECRETS,
    TOKEN,
    RecordingRunner,
    _clone,
    _commit_lfs,
    _has_lfs,
    remote,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
    worktree,  # noqa: F401 - fixture
)


async def test_the_token_is_only_in_the_push_commands_env(
    runner: RecordingRunner, worktree: Path, remote: Path
) -> None:
    lines: list[str] = []
    if _has_lfs():
        _commit_lfs(worktree, "model.bin", b"\x00weights\x01" * 64)

    await push_branch(
        _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=TOKEN, log=lines.append
    )

    start = len(runner.fact_git.argv([]))  # the subcommand follows git's path and fact's `-c` settings
    with_token = [
        argv[start : start + 2] for argv, env in runner.calls if any(s in v for s in SECRETS for v in env.values())
    ]
    expected = [["push", "--no-verify"]]
    if _has_lfs():
        expected.insert(0, ["lfs", "push"])
    assert with_token == expected
    assert not any(s in arg for s in SECRETS for argv, _ in runner.calls for arg in argv)
    assert not any(s in line for s in SECRETS for line in lines)
    for path in [worktree / ".git" / "config", remote / "config"]:
        assert not any(s in path.read_text(encoding="utf-8") for s in SECRETS)


def test_redactor_hides_token_and_header() -> None:
    redact = redactor(TOKEN)
    header = auth_header(TOKEN)
    assert TOKEN not in redact(f"remote: token {TOKEN}")
    assert header.rpartition(" ")[2] not in redact(header)
    assert redactor(None)("plain") == "plain"


def test_push_config_without_token_has_no_header() -> None:
    env = push_config("https://github.com/a/b.git", None)
    pairs = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(int(env["GIT_CONFIG_COUNT"]))}
    assert not any("extraHeader" in key for key in pairs)
    assert pairs["credential.helper"] == pairs["core.askPass"] == ""
    assert (env["GIT_TERMINAL_PROMPT"], env["GIT_ASKPASS"]) == ("0", "")  # a rejected token fails, never prompts
