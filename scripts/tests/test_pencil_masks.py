"""`pencil_masks.py` splits a pencil image into a line mask and an accent mask, a stroke over the accent in both."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from PIL import Image, ImageChops, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "pencil_masks.py"
CREAM = (240, 236, 225)
SAGE = (116, 141, 120)
DULL_SAGE = (119, 139, 125)  # as light as SAGE, about 70% as green
PENCIL = (50, 50, 50)  # what graphite multiplies the paper by: a stroke darkens what lies under it
SOLID = 180 / 255  # at least this: clearly there (graphite is not black, so its stroke is not fully opaque)
CLEAR = 20 / 255  # at most this: not there
DRAWN = (200, 100)  # the framing test's drawing, height and width; framed, each side gains at most FRAMED_MARGIN
FRAMED_MARGIN = 15
CANVAS = 240  # a source's side


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pencil_masks", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pencil_masks = load_script()


def at(mask: np.ndarray, x: int, y: int) -> float:
    return float(mask[y, x])


def drawing(disc: tuple[int, int, int, int] = (60, 60, 180, 180)) -> Image.Image:
    """Draw a small source as Gemini makes one: a sage disc on cream, crossed by a pencil stroke."""
    image = Image.new("RGB", (CANVAS, CANVAS), CREAM)
    ImageDraw.Draw(image).ellipse(disc, fill=SAGE)
    stroke = Image.new("RGB", image.size, "white")
    ImageDraw.Draw(stroke).line((20, 120, 220, 120), fill=PENCIL, width=6)
    return ImageChops.multiply(image, stroke)


def test_the_stroke_and_the_accent_separate() -> None:
    """A sage disc on cream, a pencil stroke across both: the stroke is line everywhere, the disc accent under it."""
    masks = pencil_masks.split(drawing())

    paper, disc, stroke_on_paper, stroke_on_disc = (30, 30), (120, 90), (35, 120), (120, 120)
    assert at(masks.line, *stroke_on_paper) >= SOLID
    assert at(masks.line, *stroke_on_disc) >= SOLID
    assert at(masks.line, *paper) <= CLEAR
    assert at(masks.line, *disc) <= CLEAR
    assert at(masks.accent, *disc) >= SOLID
    assert at(masks.accent, *stroke_on_disc) >= SOLID
    assert at(masks.accent, *paper) <= CLEAR
    assert at(masks.accent, *stroke_on_paper) <= CLEAR


def test_a_small_accent_is_found() -> None:
    """An accent under 1% of the image (a coffee's steam) is still the accent, not a faint line."""
    image = Image.new("RGB", (CANVAS, CANVAS), CREAM)
    ImageDraw.Draw(image).ellipse((110, 110, 130, 130), fill=SAGE)  # about 0.5% of the pixels

    masks = pencil_masks.split(image)

    assert at(masks.accent, 120, 120) >= SOLID
    assert at(masks.line, 120, 120) <= CLEAR
    assert at(masks.accent, 30, 30) <= CLEAR


def test_an_uneven_accent_comes_out_solid() -> None:
    """A duller patch in the accent, as a generated image's green has, leaves no blotch in its mask."""
    image = drawing()
    ImageDraw.Draw(image).ellipse((100, 75, 140, 105), fill=DULL_SAGE)

    masks = pencil_masks.split(image)

    assert at(masks.accent, 120, 90) == 1
    assert at(masks.line, 120, 90) <= CLEAR


def test_an_image_is_framed_to_its_drawing() -> None:
    """A small drawing in a wide empty canvas: its masks keep the drawing and a thin margin, the speck of grain is cut."""
    image = Image.new("RGB", (400, 400), CREAM)
    draw = ImageDraw.Draw(image)
    draw.rectangle((150, 100, 250, 300), fill=PENCIL)
    draw.point((20, 20), fill=PENCIL)

    masks = pencil_masks.frame(pencil_masks.split(image))

    height, width = masks.line.shape
    assert DRAWN[0] < height <= DRAWN[0] + FRAMED_MARGIN
    assert DRAWN[1] < width <= DRAWN[1] + FRAMED_MARGIN


def sources(root: Path) -> None:
    brand = root / "brand" / "pencil"
    brand.mkdir(parents=True)
    drawing().save(brand / "logomark.png")
    drawing().save(brand / "cups.jpg")
    (brand / "README.md").write_text("prompts, not a source\n")


def test_every_source_goes_to_the_app_and_the_site(tmp_path: Path) -> None:
    """Each source's two masks in both the app's folder and the site's, framed; no other file."""
    sources(tmp_path)

    assert pencil_masks.main(["--root", str(tmp_path)]) == 0

    written = {path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*.webp")}
    assert written == {
        f"{folder}/{name}-{mask}.webp"
        for folder in ("web/public/brand/pencil", "site/src/assets/pencil")
        for name in ("logomark", "cups")
        for mask in ("line", "accent")
    }
    with Image.open(tmp_path / "web" / "public" / "brand" / "pencil" / "logomark-line.webp") as mask:
        assert mask.width < CANVAS  # cut to the stroke, not the whole canvas
    assert pencil_masks.main(["--root", str(tmp_path), "--check"]) == 0


def test_check_names_each_mask_out_of_line_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A changed source, a deleted mask and a mask whose source is gone each fail `--check`, named."""
    sources(tmp_path)
    assert pencil_masks.main(["--root", str(tmp_path)]) == 0
    capsys.readouterr()
    drawing(disc=(20, 20, 100, 100)).save(tmp_path / "brand" / "pencil" / "cups.jpg")
    (tmp_path / "web" / "public" / "brand" / "pencil" / "logomark-line.webp").unlink()
    (tmp_path / "site" / "src" / "assets" / "pencil" / "gone-line.webp").write_bytes(b"")
    before = sorted(tmp_path.rglob("*.webp"))

    assert pencil_masks.main(["--root", str(tmp_path), "--check"]) == 1

    out, err = capsys.readouterr()
    assert "site/src/assets/pencil/cups-accent.webp: stale" in out
    assert "web/public/brand/pencil/logomark-line.webp: missing" in out
    assert "site/src/assets/pencil/gone-line.webp: orphaned" in out
    assert "site/src/assets/pencil/logomark-line.webp" not in out
    assert "uv run scripts/pencil_masks.py" in err
    assert sorted(tmp_path.rglob("*.webp")) == before


def test_the_hook_writes_what_changed_and_fails_until_it_is_committed(tmp_path: Path) -> None:
    """The pre-commit hook brings the masks in line and fails that once; with nothing to change it passes."""
    sources(tmp_path)

    assert pencil_masks.main(["--root", str(tmp_path), "--hook"]) == 1
    assert pencil_masks.main(["--root", str(tmp_path), "--hook"]) == 0
