"""`setup_inputs`: which paths a merge changed make the run set its workspace up again."""

from fact.worker.setup_inputs import setup_inputs


def test_manifests_lockfiles_repo_yaml_and_files_setup_names_are_inputs() -> None:
    changed = [
        "uv.lock",
        "web/pnpm-lock.yaml",
        "requirements-dev.txt",
        ".fact/repo.yaml",
        "scripts/setup.py",
        "core/src/fact/core/types.py",
        "docs/package.md",
    ]

    found = setup_inputs(changed, [["uv", "run", "python", "./scripts/setup.py"]])

    assert found == ["uv.lock", "web/pnpm-lock.yaml", "requirements-dev.txt", ".fact/repo.yaml", "scripts/setup.py"]


def test_the_program_itself_is_not_a_path() -> None:
    assert setup_inputs(["make"], [["make", "install"]]) == []
