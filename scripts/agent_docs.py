"""
Write the docs for agents of this fact version, which the site serves (`docs/spec/site.md`, Docs; `site/README.md`).

`uv run python scripts/agent_docs.py` writes `site/src/agents/<version>/`, for the fact version of the root
`pyproject.toml`: `index.md` (from `site/agents/index.md`), `layout.md` (`site/agents/layout.md`), `authoring.md`
(the authoring rules AI edit's prompt holds, `builtin/.fact/prompts/shared/authoring.md`), `sdk.md` (the SDK
reference, `scripts/agent_docs_sdk.py`), `examples.md` (each `.fact/` of `site/agents/examples/`, whole) and
`llms.txt`. Each example must pass `fact-check` at this version first, or nothing is written. Another version's folder
is never touched: once the version moves, the docs of the one before stay as they were published.

`--check` writes nothing and exits 1 when an example fails the check or this version's folder is not what the script
would write (CI's `lint` and `site` jobs).
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path
from string import Template

from agent_docs_sdk import render as sdk_page
from fact.core.fact_check import agent_docs_url
from fact.core.project_config import FACT_DIR
from fact.core.version import VERSION

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "site" / "agents"
EXAMPLES = SOURCES / "examples"
OUTPUT = ROOT / "site" / "src" / "agents"
AUTHORING = ROOT / "builtin" / ".fact" / "prompts" / "shared" / "authoring.md"
COMMAND = "uv run python scripts/agent_docs.py"
_FRONTMATTER = re.compile(r"^---\ntitle: (?P<title>.+)\n---\n+", re.MULTILINE)
_FENCES = {
    ".py": "python",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".md": "markdown",
    ".json": "json",
    "Dockerfile": "dockerfile",
}

LLMS = """\
# fact

> fact is a software factory: it turns a project's tracker issues into reviewed GitHub pull requests with coding
> agents. A project configures it in `.fact/` at the root of its home repository. These docs are for the coding agent
> that writes or fixes that folder, at fact {version}.

Check a `.fact/` with nothing of fact installed, with only `uv`, from the repository's root (`<commit>` is the commit
of fact the factory runs, else `main`):

```sh
uvx --python 3.15 --from "fact-sdk @ git+https://github.com/Kahncode/fact@<commit>#subdirectory=sdk" fact-check .fact
```

## Docs

- [Start here]({base}): what to do, and the check
- [The .fact/ layout]({base}layout.md): every file and folder
- [The authoring rules]({base}authoring.md): what fact requires of a .fact/
- [The SDK reference]({base}sdk.md): every public name of fact.sdk, and the schemas of the config files
- [Examples]({base}examples.md): whole .fact/ folders that pass the check

## Optional

- [Everything in one file]({base}llms-full.txt)
"""

AUTHORING_INTRO = """\
# The authoring rules

What fact's check and its workers require of a project's `.fact/`, at fact {version}. The schemas these rules name
(`project_yaml`, `schedule_yaml`) and the SDK snapshot are in [the SDK reference]({base}sdk.md).
"""


def _fence(path: Path) -> str:
    return _FENCES.get(path.name) or _FENCES.get(path.suffix, "")


def example_page(examples: Path = EXAMPLES) -> str:
    """Return the examples page: each example's title and text (its `README.md`), then each of its files whole."""
    intro = "Whole `.fact/` folders, each passing `fact-check` at this version. A path is under the repository's root."
    parts = [f"# Examples\n\n{intro}"]
    for example in sorted(p for p in examples.iterdir() if p.is_dir()):
        readme = (example / "README.md").read_text(encoding="utf-8")
        match = _FRONTMATTER.match(readme)
        if match is None:
            msg = f"{example / 'README.md'} has no `title:` frontmatter"
            raise ValueError(msg)
        parts.append(f"## {match['title']}\n\n{readme[match.end() :].strip()}")
        for path in sorted(p for p in (example / FACT_DIR).rglob("*") if p.is_file()):
            text = path.read_text(encoding="utf-8").rstrip("\n")
            name = path.relative_to(example).as_posix()
            parts.append(f"`{name}`:\n\n````{_fence(path)}\n{text}\n````")
    return "\n\n".join(parts) + "\n"


def pages(version: str = VERSION) -> dict[str, str]:
    """Return this version's files by name: the pages, then `llms.txt`."""
    base = agent_docs_url(version)
    index = Template((SOURCES / "index.md").read_text(encoding="utf-8"))
    authoring = AUTHORING_INTRO.format(version=version, base=base) + "\n" + AUTHORING.read_text(encoding="utf-8")
    return {
        "index.md": index.substitute(version=version, base=base.rstrip("/")),
        "layout.md": (SOURCES / "layout.md").read_text(encoding="utf-8"),
        "authoring.md": authoring,
        "sdk.md": sdk_page(version),
        "examples.md": example_page(),
        "llms.txt": LLMS.format(version=version, base=base),
    }


def example_problems(examples: Path = EXAMPLES) -> list[str]:
    """Run `fact-check` on each example's `.fact/`; return the output of each that fails."""
    problems: list[str] = []
    for example in sorted(p for p in examples.iterdir() if p.is_dir()):
        done = subprocess.run(  # noqa: S603 - this Python, fact's own check, a folder of this repository
            [sys.executable, "-m", "fact.sdk.check", str(example / FACT_DIR)],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            problems.append(f"{example.name}: fact-check failed\n{done.stdout}{done.stderr}")
    return problems


def stale(files: dict[str, str], folder: Path) -> list[str]:
    """Return the files of `folder` that differ from `files`, or that it lacks or has beyond them."""
    have = {p.name for p in folder.iterdir()} if folder.is_dir() else set()
    names = sorted(have | set(files))
    return [n for n in names if n not in files or not (folder / n).is_file() or _read(folder / n) != files[n]]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # universal newlines: a Windows checkout's CRLF reads as LF


def write(files: dict[str, str], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for stray in {p.name for p in folder.iterdir()} - set(files):
        (folder / stray).unlink()
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 when stale or an example fails")
    args = parser.parse_args(argv)
    if problems := example_problems():
        print("\n".join(problems), file=sys.stderr)
        return 1
    folder = OUTPUT / VERSION
    files = pages()
    if not args.check:
        write(files, folder)
        print(f"wrote {folder.relative_to(ROOT).as_posix()}/")
        return 0
    if changed := stale(files, folder):
        print(
            f"the docs for agents of fact {VERSION} are stale ({', '.join(changed)}): run `{COMMAND}`", file=sys.stderr
        )
        return 1
    print(f"the docs for agents of fact {VERSION} are current, and every example passes fact-check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
