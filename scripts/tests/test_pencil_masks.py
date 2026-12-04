"""`pencil_masks.py` splits a pencil image into a line mask and an accent mask, a stroke over the accent in both."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image, ImageChops, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "pencil_masks.py"
CREAM = (240, 236, 225)
SAGE = (116, 141, 120)
PENCIL = (50, 50, 50)  # what graphite multiplies the paper by: a stroke darkens what lies under it
SOLID = 180  # alpha at least this: clearly there (graphite is not black, so its stroke is not fully opaque)
CLEAR = 20  # alpha at most this: not there
DRAWN = (200, 100)  # the framing test's drawing, height and width; framed, each side gains at most FRAMED_MARGIN
FRAMED_MARGIN = 15


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pencil_masks", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pencil_masks = load_script()


def test_the_stroke_and_the_accent_separate(tmp_path: Path) -> None:
    """A sage disc on cream, a pencil stroke across both: the stroke is line everywhere, the disc accent under it."""
    source = tmp_path / "drawing.png"
    image = Image.new("RGB", (240, 240), CREAM)
    draw = ImageDraw.Draw(image)
    draw.ellipse((60, 60, 180, 180), fill=SAGE)
    stroke = Image.new("RGB", image.size, "white")
    ImageDraw.Draw(stroke).line((20, 120, 220, 120), fill=PENCIL, width=6)
    ImageChops.multiply(image, stroke).save(source)

    assert pencil_masks.main(["--input", str(source), "--output", str(tmp_path / "out" / "drawing")]) == 0

    line = Image.open(tmp_path / "out" / "drawing-line.webp").getchannel("A")
    accent = Image.open(tmp_path / "out" / "drawing-accent.webp").getchannel("A")
    paper, disc, stroke_on_paper, stroke_on_disc = (30, 30), (120, 90), (35, 120), (120, 120)
    assert line.getpixel(stroke_on_paper) >= SOLID
    assert line.getpixel(stroke_on_disc) >= SOLID
    assert line.getpixel(paper) <= CLEAR
    assert line.getpixel(disc) <= CLEAR
    assert accent.getpixel(disc) >= SOLID
    assert accent.getpixel(stroke_on_disc) >= SOLID
    assert accent.getpixel(paper) <= CLEAR
    assert accent.getpixel(stroke_on_paper) <= CLEAR


def test_a_small_accent_is_found(tmp_path: Path) -> None:
    """An accent under 1% of the image (a coffee's steam) is still the accent, not a faint line."""
    source = tmp_path / "steam.png"
    image = Image.new("RGB", (240, 240), CREAM)
    ImageDraw.Draw(image).ellipse((110, 110, 130, 130), fill=SAGE)  # about 0.5% of the pixels
    image.save(source)

    assert pencil_masks.main(["--input", str(source), "--output", str(tmp_path / "out" / "steam")]) == 0

    accent = Image.open(tmp_path / "out" / "steam-accent.webp").getchannel("A")
    line = Image.open(tmp_path / "out" / "steam-line.webp").getchannel("A")
    assert accent.getpixel((120, 120)) >= SOLID
    assert line.getpixel((120, 120)) <= CLEAR
    assert accent.getpixel((30, 30)) <= CLEAR


def drawing(path: Path, disc: tuple[int, int, int, int] = (60, 60, 180, 180)) -> None:
    """Draw a small source as Gemini makes one: a sage disc on cream, crossed by a pencil stroke."""
    image = Image.new("RGB", (240, 240), CREAM)
    ImageDraw.Draw(image).ellipse(disc, fill=SAGE)
    stroke = Image.new("RGB", image.size, "white")
    ImageDraw.Draw(stroke).line((20, 120, 220, 120), fill=PENCIL, width=6)
    path.parent.mkdir(parents=True, exist_ok=True)
    ImageChops.multiply(image, stroke).save(path)


def sources(root: Path) -> None:
    brand = root / "brand" / "pencil"
    drawing(brand / "logomark.png")
    drawing(brand / "illustrations" / "cups.jpg")
    drawing(brand / "sketches" / "boat.png")
    (brand / "sketches" / "README.md").write_text("prompts, not a source\n")


def test_every_source_goes_where_it_is_shown(tmp_path: Path) -> None:
    """The logomark to the app and the site, an illustration to the site, a sketch to the app; no other file."""
    sources(tmp_path)

    assert pencil_masks.main(["--root", str(tmp_path)]) == 0

    written = {path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*.webp")}
    assert written == {
        f"{folder}/{name}-{mask}.webp"
        for folder, names in (
            ("web/public/brand/pencil", ("logomark", "boat")),
            ("site/src/assets/pencil", ("logomark", "cups")),
        )
        for name in names
        for mask in ("line", "accent")
    }
    assert pencil_masks.main(["--root", str(tmp_path), "--check"]) == 0


def test_check_names_each_mask_out_of_line_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A changed source, a deleted mask and a mask whose source is gone each fail `--check`, named."""
    sources(tmp_path)
    assert pencil_masks.main(["--root", str(tmp_path)]) == 0
    capsys.readouterr()
    drawing(tmp_path / "brand" / "pencil" / "illustrations" / "cups.jpg", disc=(20, 20, 100, 100))
    (tmp_path / "web" / "public" / "brand" / "pencil" / "logomark-line.webp").unlink()
    (tmp_path / "brand" / "pencil" / "sketches" / "boat.png").unlink()
    before = sorted(tmp_path.rglob("*.webp"))

    assert pencil_masks.main(["--root", str(tmp_path), "--check"]) == 1

    out, err = capsys.readouterr()
    assert "site/src/assets/pencil/cups-accent.webp: stale" in out
    assert "web/public/brand/pencil/logomark-line.webp: missing" in out
    assert "web/public/brand/pencil/boat-line.webp: orphaned" in out
    assert "site/src/assets/pencil/logomark-line.webp" not in out
    assert "uv run scripts/pencil_masks.py" in err
    assert sorted(tmp_path.rglob("*.webp")) == before


def test_the_hook_writes_what_changed_and_fails_until_it_is_committed(tmp_path: Path) -> None:
    """The pre-commit hook brings the masks in line and fails that once; with nothing to change it passes."""
    sources(tmp_path)

    assert pencil_masks.main(["--root", str(tmp_path), "--hook"]) == 1
    assert pencil_masks.main(["--root", str(tmp_path), "--hook"]) == 0


def test_an_illustration_is_framed_to_its_drawing() -> None:
    """A small drawing in a wide empty canvas: its masks keep the drawing and a thin margin, the speck of grain is cut."""
    image = Image.new("RGB", (400, 400), CREAM)
    draw = ImageDraw.Draw(image)
    draw.rectangle((150, 100, 250, 300), fill=PENCIL)
    draw.point((20, 20), fill=PENCIL)

    masks = pencil_masks.frame(pencil_masks.split(image))

    height, width = masks.line.shape
    assert DRAWN[0] < height <= DRAWN[0] + FRAMED_MARGIN
    assert DRAWN[1] < width <= DRAWN[1] + FRAMED_MARGIN
