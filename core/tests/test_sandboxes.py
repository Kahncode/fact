"""A sandbox image's tag and the sandbox a workflow runs in (`fact.core.sandboxes`)."""

from pathlib import Path

import pytest
from fact.core.sandboxes import STOCK_SANDBOX, chosen_sandbox, image_tag

ON_STOCK = "ARG FACT_STOCK_IMAGE\nFROM ${FACT_STOCK_IMAGE}\nUSER root\n"


def _folder(root: Path, name: str, dockerfile: str) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return folder


@pytest.mark.parametrize(("dockerfile", "moves"), [(ON_STOCK, True), ("FROM ubuntu:24.04\n", False)])
def test_a_change_to_the_stock_folder_retags_only_an_image_built_on_it(
    tmp_path: Path, dockerfile: str, *, moves: bool
) -> None:
    stock = _folder(tmp_path / "stock é", "stock", "FROM ubuntu:24.04\n")
    box = _folder(tmp_path / "home é", "box", dockerfile)
    before = image_tag("Acme", "box", box, stock)
    (stock / "Dockerfile").write_text("FROM ubuntu:24.04\nRUN true\n", encoding="utf-8")

    assert before.startswith("fact-sandbox/acme/box:")
    assert (image_tag("Acme", "box", box, stock) != before) is moves


@pytest.mark.parametrize(
    ("named", "default", "light", "chosen"),
    [
        ("box", "base", False, "box"),
        (None, "base", False, "base"),
        (None, None, False, STOCK_SANDBOX),  # a project with no default_sandbox runs on the stock image
        (None, "base", True, STOCK_SANDBOX),  # chats and onboarding: the stock image whatever the default
        ("box", None, True, "box"),
    ],
)
def test_the_sandbox_a_workflow_runs_in(named: str | None, default: str | None, *, light: bool, chosen: str) -> None:
    assert chosen_sandbox(named, default, light=light) == chosen
