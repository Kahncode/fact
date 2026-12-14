"""
`diff_shape`: the shape of each scored run's change, measured by a `Script` (`fact.sdk.Scorer`).

For each run, the workspace is put at its result (`checkout`), and the script reads the diff of each repository from
its base to that result: `lines_changed` (added plus removed, binary files aside), `files_touched`, and
`lint_errors_added`, the `ruff` findings in the changed Python files at the result less those at the base (left out
when `ruff` is not installed in the sandbox or no Python file changed). A run that left no result scores 0 changed
lines and files. Stock: every project extending `stock` gets it; `sample: 0`, so it scores only what asks for it.
"""

from fact.sdk import Score, Scorer, Scores, Script, scorer
from pydantic import BaseModel

# the script, run with the sandbox's `python3` in the home repository's clone; its input names each repository's
# folder, result and base (`ShapeIn`), and it writes a `ShapeOut` (the step protocol: `FACT_INPUT`, `FACT_RESULT`)
MEASURE = r"""
import json, os, shutil, subprocess, tempfile
from pathlib import Path

def git(path, *args):
    return subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, check=True).stdout

def lint(files, cwd, config):
    if not files:
        return 0
    args = ["ruff", "check", "--no-cache", "--exit-zero", "--output-format", "json"]
    if config:
        args += ["--config", config]
    done = subprocess.run([*args, *files], cwd=cwd, capture_output=True, text=True, check=True)
    return len(json.loads(done.stdout or "[]"))

spec = json.loads(Path(os.environ["FACT_INPUT"]).read_text())
lines = files = added = 0
ruff = shutil.which("ruff") is not None
linted = False
for repo in spec["repos"]:
    path, head, base = repo["path"], repo.get("head"), repo.get("base")
    if not head or not base:
        continue
    python = []
    for row in git(path, "diff", "--numstat", base, head).splitlines():
        plus, minus, name = row.split("\t", 2)
        files += 1
        if plus != "-":
            lines += int(plus) + int(minus)
        if name.endswith(".py"):
            python.append(name)
    if not ruff or not python:
        continue
    linted = True
    config = str(Path(path) / "pyproject.toml") if (Path(path) / "pyproject.toml").is_file() else None
    now = [name for name in python if (Path(path) / name).is_file()]
    with tempfile.TemporaryDirectory() as folder:
        before = []
        for name in python:
            shown = subprocess.run(["git", "-C", path, "show", f"{base}:{name}"], capture_output=True)
            if shown.returncode == 0:
                (Path(folder) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(folder) / name).write_bytes(shown.stdout)
                before.append(name)
        added += lint(now, path, config) - lint(before, folder, config)
result = {"lines_changed": lines, "files_touched": files, "lint_errors_added": added if linted else None}
Path(os.environ["FACT_RESULT"]).write_text(json.dumps(result))
"""


class RepoAt(BaseModel):
    path: str  # the clone's folder in the workspace
    head: str | None = None  # the scored run's result there, None for none
    base: str | None = None  # what it changed from


class ShapeIn(BaseModel):
    repos: list[RepoAt]


class ShapeOut(BaseModel):
    lines_changed: int
    files_touched: int
    lint_errors_added: int | None = None


@scorer("diff_shape", sample=0.0, batch=10)
class DiffShape(Scorer):
    measure = Script("Measure the diff", run=["python3", "-c", MEASURE], input=ShapeIn, output=ShapeOut, writes=False)

    async def steps(self) -> dict[str, Scores]:
        found: dict[str, Scores] = {}
        for target in self.targets:
            result = await self.checkout(target)
            repos = [RepoAt(path=r.path, head=r.head, base=r.base) for r in result.repos.values()]
            shape = await self.measure(ShapeIn(repos=repos))
            scores: Scores = {
                "lines_changed": float(shape.lines_changed),
                "files_touched": float(shape.files_touched),
            }
            if shape.lint_errors_added is not None:
                scores["lint_errors_added"] = Score(value=float(shape.lint_errors_added), note="ruff findings")
            found[target.run_id] = scores
        return found
