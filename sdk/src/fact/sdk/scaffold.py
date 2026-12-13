"""
Write a new project's own `.fact/` where a repository lacks it: `python -m fact.sdk.scaffold` (or `fact-scaffold`).

The factory's `onboard` workflow runs it as its `scaffold` step, a `Script` in the run's sandbox, in the home
repository's clone (`docs/spec/12-integrations.md`, Onboarding a project), by the step protocol: its input
(`fact.core.onboarding.ScaffoldInput`: the project, its home and the person's choices) is the JSON file `FACT_INPUT`
names, its result (`ScaffoldResult`) goes to `FACT_RESULT`.

It writes `.fact/project.yaml` with `extends: stock` (the project's workflows, hooks and prompts are fact's own,
`docs/spec/06-workflow-authoring.md`, Shared workflows) and the choices (the home its one repository, its issues the
tasks or none, one runner pool `default` with no type, how it runs being its runners' own; with `workflows.plan: plan`,
the default `planning.direct_paths` and an empty `classify:`), and `.fact/repo.yaml` (`template/repo.yaml`, beside
this module), nothing else. Each file is written only where the clone has none (but `project.yaml` again when the
default branch has none: its choices were answered in this run, while a restarted run resumes from the branch an
earlier run pushed, whose `project.yaml` holds the earlier choices), so a `.fact/` a person wrote keeps every file of
its own. It commits what it wrote and returns the files and the diff of `.fact/` against the default branch, which
the `review` gate shows; no diff means the default branch's `.fact/` is the whole config already. With `diff_only` in
its input it writes nothing and returns that diff alone: the `onboard` workflow asks for it again once its agents
changed the branch.
"""

import json
import os
import subprocess
import sys
from importlib import resources
from pathlib import Path

import yaml
from fact.core.onboarding import DIFF_MAX_BYTES, SCAFFOLD_POOL, ScaffoldInput, ScaffoldResult
from fact.core.payload_text import cut_text
from fact.core.project_config import FACT_DIR, PROJECT_FILE
from fact.core.project_extends import STOCK
from fact.core.step_protocol import INPUT_ENV, RESULT_ENV
from fact.core.version import VERSION

COMMIT_MESSAGE = "chore(fact): add fact's config, extending fact's stock workflows"
# `planning.direct_paths`: what a planning run pushes straight to the default branch, the docs and top-level Markdown.
PLANNING_PATHS = ("docs/**", "*.md")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's empty tree, the base of a home with no default branch
HOME_ROLE = "app"  # the home's role in `project.yaml`: one repository per project
REPO_FILE = "repo.yaml"


def fact_range(version: str = VERSION) -> str:
    """Return the `fact` range of this version's minor, such as `~0.9`."""
    major, minor, *_ = version.split(".")
    return f"~{major}.{minor}"


def project_yaml(spec: ScaffoldInput) -> str:
    """Return `.fact/project.yaml` from the person's choices: the home its one repository."""
    choices = spec.choices
    config: dict[str, object] = {"name": spec.project, "fact": spec.fact_range or fact_range(), "extends": STOCK}
    config["repositories"] = [{"full_name": spec.home, "role": HOME_ROLE, "default_branch": spec.default_branch}]
    if (tasks := choices.task_repository(spec.home)) is not None:
        config["task_source"] = {"type": "github", "repo": tasks}
    config["workflows"] = {"plan": "plan"}
    config["planning"] = {"direct_paths": list(PLANNING_PATHS)}
    # the project's own pool, which onboarding's `connect` gets a runner for; how it runs is the runner's own (the
    # `runner_pool` choice is Connect a runner's `--type`, never the project's)
    config["pools"] = [{"name": SCAFFOLD_POOL, "max_concurrent_runs": 2}]
    config["runner_pool"] = SCAFFOLD_POOL
    config["classify"] = {}  # the project's own classify paths (`always_review_paths`, `review_before_merge_paths`)
    header = (
        "# The project's fact config (docs: https://github.com/Kahncode/fact), written by onboarding.\n"
        "# `extends: stock`: its workflows, hooks and prompts are fact's own, which a file of this .fact/ at the same\n"
        "# path replaces whole.\n"
    )
    return header + yaml.safe_dump(config, sort_keys=False)


def scaffold_files(spec: ScaffoldInput) -> dict[str, str]:
    """Return what the scaffold writes, each file's text by its path under `.fact/`: `project.yaml` and `repo.yaml`."""
    repo = (resources.files("fact.sdk") / "template" / REPO_FILE).read_text(encoding="utf-8")
    return {PROJECT_FILE: project_yaml(spec), REPO_FILE: repo}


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

    When it does not, New project asked for the person's choices for this run, and a `project.yaml` on the clone's
    branch is one an earlier, stopped or rejected run pushed from older choices: it is written again from these.
    """
    tip = f"refs/remotes/origin/{default_branch}:{FACT_DIR}/{PROJECT_FILE}"
    return _run(clone, "cat-file", "-e", tip, check=False).returncode == 0


def scaffold(clone: Path, spec: ScaffoldInput) -> ScaffoldResult:
    """Write the missing files in `clone`'s `.fact/`, commit them, and return them with the `.fact/` diff."""
    if spec.diff_only:  # the agents wrote since: nothing to add, only the diff `review` shows
        return ScaffoldResult(diff=cut_text(fact_diff(clone, spec.default_branch), DIFF_MAX_BYTES))
    rewrite = frozenset() if on_default_branch(clone, spec.default_branch) else frozenset({PROJECT_FILE})
    written = write_missing(clone, scaffold_files(spec), rewrite)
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
