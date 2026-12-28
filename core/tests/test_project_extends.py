"""A project's `extends`: `stock` or a repository at a ref, told apart by shape; nothing else is a base."""

from pathlib import Path

import pytest
from fact.core.config_files import ConfigError
from fact.core.project_extends import ExtendsConfig, names_a_base, read_extends

HEAD = 'name: acme\nfact: ">=0.36"\nrepositories: [{full_name: acme/app, role: app}]\n'


def _fact_dir(tmp_path: Path, text: str) -> Path:
    (tmp_path / "project.yaml").write_text(text, encoding="utf-8")
    return tmp_path


def test_a_base_is_stock_or_a_repository_at_a_ref_with_its_folder_defaulting_to_fact(tmp_path: Path) -> None:
    assert read_extends(_fact_dir(tmp_path, HEAD + "extends: stock\n")) == "stock"
    mapping = read_extends(_fact_dir(tmp_path, HEAD + "extends: {repo: acme/base, ref: stock}\n"))
    assert mapping == ExtendsConfig(repo="acme/base", ref="stock", path=".fact")  # `stock` as a ref is only a ref
    assert read_extends(_fact_dir(tmp_path, HEAD)) is None


@pytest.mark.parametrize(
    "extends",
    [
        "standard",  # only the bare word `stock` names fact's own
        "{repo: acme/base}",  # no ref
        "{repo: acme, ref: main}",
        "{repo: acme/base, ref: --upload-pack=x}",  # never a git option
        "{repo: acme/base, ref: main, path: ../outside}",
        "{repo: acme/base, ref: main, extra: 1}",
    ],
)
def test_anything_else_is_refused(tmp_path: Path, extends: str) -> None:
    with pytest.raises(ConfigError):
        read_extends(_fact_dir(tmp_path, HEAD + f"extends: {extends}\n"))


def test_a_base_naming_a_base_is_told_by_its_key_whatever_the_rest_of_its_file(tmp_path: Path) -> None:
    assert names_a_base(_fact_dir(tmp_path, "unknown_key: 1\nextends: whatever\n"))
    assert not names_a_base(_fact_dir(tmp_path, HEAD))
    assert not names_a_base(tmp_path / "missing")
