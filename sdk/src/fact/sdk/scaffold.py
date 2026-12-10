"""
Write fact's template where a repository's `.fact/` lacks it: `python -m fact.sdk.scaffold` (or `fact-scaffold`).

The factory's `onboard` workflow runs it as its `scaffold` step, a `Script` in the run's sandbox, in the home
repository's clone (`docs/spec/12-integrations.md`, Onboarding a project), by the step protocol: its input
(`fact.core.onboarding.ScaffoldInput`: the project, its home and the person's choices) is the JSON file `FACT_INPUT`
names, its result (`ScaffoldResult`) goes to `FACT_RESULT`.

It writes `.fact/project.yaml` from the choices (the home its one repository, its issues the tasks or none, one runner
pool `default` with no type, how it runs being its runners' own; with `workflows.plan: plan` and the default `planning.direct_paths`), `.fact/repo.yaml`, and the stock
`standard` workflow (its `ship`'s `on_green` and its `harness` from the choices too) and `plan` workflow with their settings and prompts, and the
`route` hook sending every task to `standard` (`template/`, beside this module), each file only where the clone has none (but
`project.yaml` again when the default branch has none: its choices were answered in this run, while a restarted run
resumes from the branch an earlier run pushed, whose `project.yaml` holds the earlier choices), so a `.fact/` a
person wrote keeps every file of its own; one with workflows of its own gets no stock workflow, prompt or `route` hook. It commits what it wrote and returns the files and the diff of `.fact/`
against the default branch, which the `review` gate shows; no diff means the default branch's `.fact/` is the whole
config already. With `diff_only` in its input it writes nothing and returns that diff alone: the `onboard` workflow
asks for it again once its agents changed the branch.
"""

import json
import os
import subprocess
import sys
from importlib import resources
from pathlib import Path

import yaml
from fact.core.onboarding import DIFF_MAX_BYTES, TEMPLATE_POOL, OnboardingChoices, ScaffoldInput, ScaffoldResult
from fact.core.project_config import FACT_DIR, PROJECT_FILE
from fact.core.step_protocol import INPUT_ENV, RESULT_ENV
from fact.core.types import cut_text
from fact.core.version import VERSION

COMMIT_MESSAGE = "chore(fact): add fact's config, the stock standard and plan workflows and their prompts"
# `planning.direct_paths`: what a planning run pushes straight to the default branch, the docs and top-level Markdown.
PLANNING_PATHS = ("docs/**", "*.md")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's empty tree, the base of a home with no default branch
HOME_ROLE = "app"  # the home's role in `project.yaml`: one repository per project
STANDARD_PY = "workflows/standard.py"
STANDARD_ON_GREEN = 'on_green="wait"'  # the template's merging: a person reviews every PR
PI_MODEL = "moonshotai/kimi-k2"  # Pi's model through OpenRouter, until the project's AI edit picks another
# Each harness choice: the name `standard.py` imports from `fact.sdk` and the value of `Standard.harness`
HARNESSES: dict[str, tuple[str, str]] = {
    "claude_code": ("claude_code", "claude_code()"),
    "codex": ("codex", "codex()"),
    "pi": ("pi", f'pi(provider="openrouter", model="{PI_MODEL}")'),
}


def fact_range(version: str = VERSION) -> str:
    """Return the `fact` range of this version's minor, such as `~0.9`."""
    major, minor, *_ = version.split(".")
    return f"~{major}.{minor}"


def project_yaml(spec: ScaffoldInput) -> str:
    """Return `.fact/project.yaml` from the person's choices: the home its one repository."""
    choices = spec.choices
    config: dict[str, object] = {"name": spec.project, "fact": spec.fact_range or fact_range()}
    config["repositories"] = [{"full_name": spec.home, "role": HOME_ROLE, "default_branch": spec.default_branch}]
    if (tasks := choices.task_repository(spec.home)) is not None:
        config["task_source"] = {"type": "github", "repo": tasks}
    config["workflows"] = {"default": "standard", "plan": "plan"}
    config["planning"] = {"direct_paths": list(PLANNING_PATHS)}
    # the project's own pool, which onboarding's `connect` gets a runner for; how it runs is the runner's own (the
    # `runner_pool` choice is Connect a runner's `--type`, never the project's)
    config["pools"] = [{"name": TEMPLATE_POOL, "max_concurrent_runs": 2}]
    config["runner_pool"] = TEMPLATE_POOL
    header = "# The project's fact config (docs: https://github.com/Kahncode/fact), written by onboarding.\n"
    return header + yaml.safe_dump(config, sort_keys=False)


def standard_py(text: str, choices: OnboardingChoices) -> str:
    """
    Return the stock `Standard` with the chosen merging (`ship`'s `on_green`) and harness (`Standard.harness`).

    The template's own text is the default (`on_green="wait"`, `claude_code()`), which the other choices replace.
    """
    name, value = HARNESSES[choices.harness]
    replacements = (
        (STANDARD_ON_GREEN, f'on_green="{choices.merging}"'),
        (", claude_code, ", f", {name}, "),  # its import from `fact.sdk`
        ("harness = claude_code()", f"harness = {value}"),
    )
    for default, chosen in replacements:
        if text.count(default) != 1:
            msg = f"the template's {STANDARD_PY} holds `{default}` {text.count(default)} times, not once"
            raise ValueError(msg)
        text = text.replace(default, chosen)
    return text


def template_files(spec: ScaffoldInput) -> dict[str, str]:
    """Return the template, each file's text by its path under `.fact/`."""
    files = {PROJECT_FILE: project_yaml(spec)}
    root = resources.files("fact.sdk") / "template"
    pending = [(root, "")]
    while pending:
        folder, prefix = pending.pop()
        for entry in folder.iterdir():
            if entry.is_dir():
                if entry.name != "__pycache__":
                    pending.append((entry, f"{prefix}{entry.name}/"))
            else:
                files[f"{prefix}{entry.name}"] = entry.read_text(encoding="utf-8")
    files[STANDARD_PY] = standard_py(files[STANDARD_PY], spec.choices)
    return dict(sorted(files.items()))


def wanted(clone: Path, files: dict[str, str]) -> dict[str, str]:
    """Leave out the stock workflows, their prompts and the stock `route` (which names them) when the clone has workflows."""
    if not any((clone / FACT_DIR / "workflows").glob("*.py")):
        return files
    return {name: text for name, text in files.items() if not name.startswith(("workflows/", "prompts/", "hooks/"))}


def write_missing(clone: Path, files: dict[str, str], rewrite: frozenset[str] = frozenset()) -> list[str]:
    """Write each file the clone's `.fact/` lacks, or those in `rewrite` that differ; return their paths."""
    written: list[str] = []
    for name, text in files.items():
        path = clone / FACT_DIR / name
        if path.exists() and (name not in rewrite or path.read_text(encoding="utf-8") == text):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(f"{FACT_DIR}/{name}")
    return written


def _git(clone: Path, *args: str) -> str:
    return _run(clone, *args).stdout


def _run(clone: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    argv = ["git", *args]
    return subprocess.run(argv, cwd=clone, capture_output=True, text=True, check=check)  # noqa: S603


def fact_diff(clone: Path, default_branch: str) -> str:
    """Return the diff of `.fact/` from the default branch (or nothing, for a home without one) to `HEAD`."""
    base = f"refs/remotes/origin/{default_branch}"
    known = _run(clone, "rev-parse", "--verify", "--quiet", base, check=False)
    return _git(clone, "diff", base if known.returncode == 0 else EMPTY_TREE, "HEAD", "--", FACT_DIR)


def on_default_branch(clone: Path, default_branch: str) -> bool:
    """
    Whether the default branch holds `.fact/project.yaml` already.

    When it does not, `configure` asked for the person's choices in this run, and a `project.yaml` on the clone's
    branch is one an earlier, stopped or rejected run pushed from older choices: it is written again from these.
    """
    tip = f"refs/remotes/origin/{default_branch}:{FACT_DIR}/{PROJECT_FILE}"
    return _run(clone, "cat-file", "-e", tip, check=False).returncode == 0


def scaffold(clone: Path, spec: ScaffoldInput) -> ScaffoldResult:
    """Write the missing template files in `clone`, commit them, and return them with the `.fact/` diff."""
    if spec.diff_only:  # the agents wrote since: nothing to add, only the diff `review` shows
        return ScaffoldResult(diff=cut_text(fact_diff(clone, spec.default_branch), DIFF_MAX_BYTES))
    rewrite = frozenset() if on_default_branch(clone, spec.default_branch) else frozenset({PROJECT_FILE})
    written = write_missing(clone, wanted(clone, template_files(spec)), rewrite)
    if written:
        _git(clone, "add", "--", *written)
        _git(clone, "commit", "--no-verify", "-m", COMMIT_MESSAGE)
    diff = cut_text(fact_diff(clone, spec.default_branch), DIFF_MAX_BYTES)
    return ScaffoldResult(written=written, diff=diff)


def main() -> int:
    """Run by the step protocol: the input from `FACT_INPUT`, the result to `FACT_RESULT`."""
    spec = ScaffoldInput.model_validate_json(Path(os.environ[INPUT_ENV]).read_text(encoding="utf-8"))
    try:
        result = scaffold(Path.cwd(), spec)
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(f"{' '.join(map(str, exc.cmd))} failed: {exc.stderr or ''}\n")  # the step's log says why
        return 1
    Path(os.environ[RESULT_ENV]).write_text(json.dumps(result.model_dump(mode="json")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
