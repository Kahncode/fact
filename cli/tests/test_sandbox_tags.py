"""`fact cleanup` keeps the images built on the stock image of this checkout and of each remaining factory pin."""

from pathlib import Path

from fact.cli.removal import Report
from fact.cli.sandbox_tags import STOCK_IN_CHECKOUT, named_tags
from fact.core.sandboxes import STOCK_FOLDER, image_tag, stock_tag
from fact.core.settings import Settings

KEPT, GONE = "1" * 40, "2" * 40
ON_STOCK = "ARG FACT_STOCK_IMAGE\nFROM ${FACT_STOCK_IMAGE}\n"


def _factory_pin(settings: Settings, sha: str, dockerfile: str) -> Path:
    folder = settings.pinned_dir / "factory" / sha / STOCK_IN_CHECKOUT
    folder.mkdir(parents=True)
    (folder / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return folder


def test_a_project_image_is_kept_on_the_stock_image_of_each_remaining_factory_version(settings: Settings) -> None:
    kept = _factory_pin(settings, KEPT, "FROM ubuntu:24.04\nRUN kept\n")
    gone = _factory_pin(settings, GONE, "FROM ubuntu:24.04\nRUN gone\n")
    box = settings.pinned_dir / "projects" / "Acme" / ("a" * 40) / ".fact" / "sandboxes" / "box"
    box.mkdir(parents=True)
    (box / "Dockerfile").write_text(ON_STOCK, encoding="utf-8")
    report = Report(dry_run=False, echo=lambda _line: None)
    report.removed.append(f"pinned/factory/{GONE}")  # removed by this cleanup just before

    tags = named_tags(settings, report)

    assert tags is not None
    expected = {
        stock_tag(STOCK_FOLDER),
        stock_tag(kept),
        *(image_tag("Acme", "box", box, s) for s in (STOCK_FOLDER, kept)),
    }
    assert tags == expected
    assert image_tag("Acme", "box", box, gone) not in tags
