"""A project's `.fact/` laid over its base: what the base gives, what the project keeps, and its check."""

import subprocess
from pathlib import Path

import pytest
from fact.sdk.check import main
from fact.sdk.extends import ExtendsError, checked_tree, combine, combined_version

PROJECT = 'name: acme\nfact: "~0.27"\nrepositories: [{full_name: acme/app, role: app}]\n'


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def _git(*args: str, cwd: Path) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout.strip()


def test_the_base_gives_its_code_and_prompts_and_the_project_keeps_its_own_files(tmp_path: Path) -> None:
    base = _write(
        tmp_path / "base",
        {
            "project.yaml": "name: base\n",
            "repo.yaml": "lint: [[base]]\n",
            "workflows/standard.py": "# base\n",
            "prompts/implement.md": "base implement\n",
            "prompts/review.md": "base review\n",
            "hooks/route.py": "# base route\n",
            "templates/pr_body.md": "base body\n",
            "schedules/nightly.yaml": "cron: x\n",
            "sandboxes/python/Dockerfile": "FROM base\n",
        },
    )
    project = _write(tmp_path / "project", {"project.yaml": PROJECT, "prompts/review.md": "own review\n"})

    combine(project, base, tmp_path / "out" / ".fact")

    out = tmp_path / "out" / ".fact"
    files = {p.relative_to(out).as_posix(): p.read_text(encoding="utf-8") for p in out.rglob("*") if p.is_file()}
    assert files == {
        "project.yaml": PROJECT,
        "workflows/standard.py": "# base\n",
        "prompts/implement.md": "base implement\n",
        "prompts/review.md": "own review\n",  # the project's file replaces the base's whole
        "hooks/route.py": "# base route\n",
        "templates/pr_body.md": "base body\n",
    }  # never the base's project.yaml, repo.yaml, schedules/ or sandboxes/


def test_a_base_that_itself_extends_a_base_is_refused(tmp_path: Path) -> None:
    base = _write(tmp_path / "base", {"project.yaml": "extends: stock\n", "workflows/x.py": ""})
    project = _write(tmp_path / "project", {"project.yaml": PROJECT})

    with pytest.raises(ExtendsError, match="itself extends a base"):
        combine(project, base, tmp_path / "out")


def test_the_config_version_moves_with_either_tree() -> None:
    assert combined_version("b1", "h1") != combined_version("b2", "h1") != combined_version("b1", "h2")
    assert len(combined_version("b1", "h1")) == len("f" * 40)  # as long as a tree hash: it fits the build id


def test_a_repository_base_is_fetched_at_its_ref_for_the_check(tmp_path: Path) -> None:
    seed = _write(tmp_path / "seed", {".fact/prompts/shared.md": "v1\n", "README.md": "x\n"})
    _git("init", "-q", "-b", "main", cwd=seed)
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base", cwd=seed)
    project = _write(tmp_path / "home" / ".fact", {"project.yaml": PROJECT + "extends: {repo: acme/base, ref: main}\n"})

    with checked_tree(project, remote_url=lambda _repo: seed.as_uri()) as checked:
        assert (checked / "prompts" / "shared.md").read_text(encoding="utf-8") == "v1\n"
        assert (checked / "project.yaml").read_text(encoding="utf-8").startswith("name: acme")
    assert not checked.exists()  # a temporary folder

    with checked_tree(_write(tmp_path / "plain" / ".fact", {"project.yaml": PROJECT})) as plain:
        assert plain == tmp_path / "plain" / ".fact"  # no base: the folder itself


def test_a_checkout_holding_only_its_config_and_extending_stock_passes(tmp_path: Path) -> None:
    fact_dir = _write(
        tmp_path / ".fact",
        {"project.yaml": PROJECT + "extends: stock\n", "repo.yaml": "test: [[uv, run, pytest]]\n"},
    )

    assert main([str(fact_dir)]) == 0  # fact's own `standard`, `plan`, prompts and `route` hook, from this fact


def test_a_base_whose_code_reads_an_experiment_is_refused(tmp_path: Path) -> None:
    reads = (
        "class Standard:\n    async def steps(self):\n        if await self.experiment('greeting'):\n            pass\n"
    )
    base = _write(tmp_path / "base", {"workflows/standard.py": reads, "hooks/route.py": "# route\n"})
    project = _write(tmp_path / "project", {"project.yaml": PROJECT})
    with pytest.raises(ExtendsError, match=r"workflows/standard.py.*self\.experiment"):
        combine(project, base, tmp_path / "out")
