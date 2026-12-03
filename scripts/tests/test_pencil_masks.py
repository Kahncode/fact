"""`pencil_masks.py` splits a pencil image into a line mask and an accent mask, a stroke over the accent in both."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from PIL import Image, ImageChops, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "pencil_masks.py"
CREAM = (240, 236, 225)
SAGE = (116, 141, 120)
PENCIL = (50, 50, 50)  # what graphite multiplies the paper by: a stroke darkens what lies under it
SOLID = 180  # alpha at least this: clearly there (graphite is not black, so its stroke is not fully opaque)
CLEAR = 20  # alpha at most this: not there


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
