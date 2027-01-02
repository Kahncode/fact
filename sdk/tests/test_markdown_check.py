"""`fact-markdown` fails on Markdown over fact's line and file limits, and `--fix` breaks prose without changing it."""

import subprocess
from pathlib import Path

import pytest
from fact.sdk.markdown_check import main
from fact.sdk.markdown_lines import LINE_LIMIT

LONG = "word " * 40  # 200 characters of prose


def words(length: int) -> str:
    """Return prose of exactly `length` characters."""
    return ("ab " * length)[: length - 1] + "c"


def git(root: Path, *args: str) -> None:
    command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false", *args]
    subprocess.run(command, cwd=root, check=True, capture_output=True, timeout=30)  # noqa: S603


def repository(root: Path, files: dict[str, str]) -> Path:
    git(root, "init", "-q")
    write(root, files)
    git(root, "add", ".")
    git(root, "commit", "-qm", "base", "--allow-empty")
    return root


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(text.encode("utf-8"))


def run(capsys: pytest.CaptureFixture[str], root: Path, *args: str) -> tuple[int, list[str]]:
    code = main([str(root), *args])
    out, err = capsys.readouterr()
    return code, (out + err).splitlines()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"# T\n\n{words(121)}\n", ["a.md:3: 121 characters (limit 120)"]),
        (f"{words(120)}\r\n", []),
        (f"|a|\n|-|\n|{words(599)}|\n", ["a.md:3: 601 characters (limit 600)"]),
        (f"|a|\n|-|\n|{words(598)}|\n", []),
        (f"```\n{LONG}\n```\n", []),
        (f"---\nsummary: {LONG}\n---\n\ntext\n", []),
        (f"- [{LONG}](https://example.com/page).\n> https://example.com/{'x' * 150}\n", []),
        (("é" * 100 + "\n") * 360 + "a", ["a.md: 36001 characters (limit 36000)"]),
        (("é" * 100 + "\r\n") * 360, []),
    ],
)
def test_a_line_or_file_over_its_limit_fails_naming_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, expected: list[str]
) -> None:
    root = repository(tmp_path, {"a.md": text})
    assert run(capsys, root) == (1 if expected else 0, expected)


def test_excluded_and_untracked_files_are_not_checked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repository(tmp_path, {"gen/deep/a.md": LONG, "b.txt": LONG})
    write(root, {"scratch.md": LONG})
    assert run(capsys, root, "--exclude", "gen/**") == (0, [])


def test_changed_since_checks_what_the_change_touches(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repository(tmp_path, {"old.md": LONG, "committed.md": "a\n", "edited.md": "a\n"})
    git(root, "tag", "base")
    write(root, {"committed.md": LONG})
    git(root, "commit", "-qam", "change")
    write(root, {"edited.md": LONG, "new.md": LONG})

    code, lines = run(capsys, root, "--changed-since", "base")

    assert code == 1
    assert [line.split(":")[0] for line in lines] == ["committed.md", "edited.md", "new.md"]


@pytest.mark.parametrize("ref", ["no-such-ref", ""])
def test_changed_since_a_ref_git_cannot_read_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], ref: str
) -> None:
    code, lines = run(capsys, repository(tmp_path, {"a.md": "a\n"}), "--changed-since", ref)
    assert code > 1  # not the code of a problem found
    assert f"--changed-since {ref}".strip() in lines[0]


def test_fix_breaks_prose_and_leaves_every_other_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kept = ["# A  title ", "", "```", LONG, "```", "", "|a |", "|--|", "|b  |", "", "short  ", "line\\", "end", ""]
    long = [LONG.strip(), "", f"1. {LONG.strip()}", "", f"> - {LONG.strip()}"]
    root = repository(tmp_path, {"a.md": "\r\n".join([*kept, *long]) + "\r\n"})

    assert run(capsys, root, "--fix") == (0, [])

    data = (root / "a.md").read_bytes().decode("utf-8")
    assert data.count("\n") == data.count("\r\n")
    lines = data.split("\r\n")[:-1]
    assert lines[: len(kept)] == kept
    broken = lines[len(kept) :]
    assert max(map(len, broken)) <= LINE_LIMIT
    first, item, quote = "\n".join(broken).split("\n\n")
    assert all(line.startswith("word") for line in first.split("\n"))
    assert [line[:3] for line in item.split("\n")] == ["1. ", "   "]
    assert [line[:4] for line in quote.split("\n")] == ["> - ", ">   "]
    assert " ".join(first.split()) == LONG.strip()


@pytest.mark.parametrize("tail", ["- x", "+ x", "* x", "# x", "> x", "1. x", "2) x", "---", "==="])
def test_fix_never_starts_a_line_with_a_new_block(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], tail: str
) -> None:
    head = f"{words(115)} end"  # 119 characters: nothing of the tail fits after it
    root = repository(tmp_path, {"a.md": f"{head} {tail}\n"})

    assert run(capsys, root, "--fix") == (0, [])

    fixed = (root / "a.md").read_bytes()
    first, second = fixed.decode().splitlines()
    assert second == f"end {tail}"
    assert f"{first} {second}" == f"{head} {tail}"
    assert run(capsys, root, "--fix") == (0, [])
    assert (root / "a.md").read_bytes() == fixed


def test_fix_reports_a_line_it_cannot_break_safely(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repository(tmp_path, {"a.md": f"# {LONG}\n\n`{'x  ' * 50}y`\n"})  # two spaces in code: a break loses one
    before = (root / "a.md").read_bytes()

    code, lines = run(capsys, root, "--fix")

    assert code == 1
    assert [line.split(": ")[0] for line in lines] == ["a.md:1", "a.md:3"]
    assert (root / "a.md").read_bytes() == before
