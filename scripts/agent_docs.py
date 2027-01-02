"""
Write fact's docs for agents, which every factory and the site serve (`docs/spec/site.md`, Docs; `core/README.md`).

`uv run python scripts/agent_docs.py` writes `core/src/fact/core/agent_docs_pages/`: the index and each page of
`fact.core.agent_docs.AgentPage`, from its source of the same name in `scripts/agent_docs_sources/`. A source is written
by hand; a `$name` in it is filled from what fact itself reads, so it cannot drift: the authoring rules
(`builtin/.fact/prompts/shared/authoring_*.md`), the schemas, the SDK (`scripts/agent_docs_sdk.py`), the API's
routes (`scripts/agent_docs_api.py`) and the examples (`scripts/agent_docs_sources/examples/`), each of which must pass
`fact-check`.

Nothing is written when an example fails, a listed page has no source, the index does not link every page, or a page
links one that does not exist. `--check` writes nothing and exits 1 for those too, or when the pages are not what the
script would write (CI's `lint` job).
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path
from string import Template

from agent_docs_api import routes
from agent_docs_sdk import json_block, names
from fact.core import sandbox_contract, step_protocol
from fact.core.agent_docs import INDEX, PAGES_DIR, AgentPage
from fact.core.fact_check import PYTHON, check_line, sdk_source
from fact.core.project_config import FACT_DIR, ProjectConfig
from fact.core.schedule_config import ScheduleConfig
from fact.core.version import VERSION

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "scripts" / "agent_docs_sources"
EXAMPLES = SOURCES / "examples"
RULES = ROOT / "builtin" / ".fact" / "prompts" / "shared"
COMMAND = "uv run python scripts/agent_docs.py"
_FRONTMATTER = re.compile(r"^---\ntitle: (?P<title>.+)\n---\n+", re.MULTILINE)
_LINK = re.compile(r"\]\((?P<page>[\w./-]+\.md)\)")  # a relative link to a page
_FENCES = {
    ".py": "python",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".md": "markdown",
    ".json": "json",
    "Dockerfile": "dockerfile",
}


def _rules(domain: str) -> str:
    return _read(RULES / f"authoring_{domain}.md").rstrip()


def _fence(path: Path) -> str:
    return _FENCES.get(path.name) or _FENCES.get(path.suffix, "")


def examples() -> str:
    """Return each example's title and text (its `example.md`), then each of its files whole."""
    parts: list[str] = []
    for example in sorted(p for p in EXAMPLES.iterdir() if p.is_dir()):
        readme = _read(example / "example.md")
        match = _FRONTMATTER.match(readme)
        if match is None:
            msg = f"{example / 'README.md'} has no `title:` frontmatter"
            raise ValueError(msg)
        parts.append(f"## {match['title']}\n\n{readme[match.end() :].strip()}")
        for path in sorted(p for p in (example / FACT_DIR).rglob("*") if p.is_file()):
            text = _read(path).rstrip("\n")
            parts.append(f"`{path.relative_to(example).as_posix()}`:\n\n````{_fence(path)}\n{text}\n````")
    return "\n\n".join(parts)


def slots() -> dict[str, dict[str, str]]:
    """Return what fills each page's `$name`s, by page."""
    return {
        INDEX: {"version": VERSION},
        AgentPage.CONFIG: {
            "minor": VERSION.rpartition(".")[0],
            "rules": _rules("config"),
            "project_schema": json_block(ProjectConfig.model_json_schema()),
            "schedule_schema": json_block(ScheduleConfig.model_json_schema()),
        },
        AgentPage.WORKFLOWS: {"rules": _rules("workflows")},
        AgentPage.SANDBOXES: {"rules": _rules("sandboxes"), "contract": json_block(sandbox_contract.contract())},
        AgentPage.CHECK: {
            "command": check_line("<commit>"),
            "markdown_command": f'uvx --python {PYTHON} --from "{sdk_source("<commit>")}" fact-markdown',
        },
        AgentPage.EXAMPLES: {"examples": examples()},
        AgentPage.SDK: {"version": VERSION, "names": names(), "step_protocol": json_block(step_protocol.contract())},
        AgentPage.API: {"routes": routes(ROOT / "api")},
    }


def pages() -> dict[str, str]:
    """Return the text of the index and of every page, by path; a page with no source is an error."""
    filled = slots()
    return {str(name): Template(_read(SOURCES / name)).substitute(filled.get(name, {})) for name in (INDEX, *AgentPage)}


def link_problems(files: dict[str, str]) -> list[str]:
    """Return each link to a page that does not exist, and each page the index does not link."""
    linked = {name: set(_LINK.findall(text)) for name, text in files.items()}
    problems = [
        f"{name} links {page}, which is no page" for name in files for page in sorted(linked[name] - set(files))
    ]
    return problems + [f"{INDEX} does not link {page}" for page in AgentPage if page not in linked[INDEX]]


def example_problems() -> list[str]:
    """Run `fact-check` on each example's `.fact/`; return the output of each that fails."""
    problems: list[str] = []
    for example in sorted(p for p in EXAMPLES.iterdir() if p.is_dir()):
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
    return [n for n in names if n not in files or n not in have or _read(folder / n) != files[n]]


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
    files = pages()
    if problems := link_problems(files) + example_problems():
        print("\n".join(problems), file=sys.stderr)
        return 1
    if not args.check:
        write(files, PAGES_DIR)
        print(f"wrote {PAGES_DIR.relative_to(ROOT).as_posix()}/")
        return 0
    if changed := stale(files, PAGES_DIR):
        print(f"the docs for agents are stale ({', '.join(changed)}): run `{COMMAND}`", file=sys.stderr)
        return 1
    print("the docs for agents are current, and every example passes fact-check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
