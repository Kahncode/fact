"""`web_sketches.py` makes a generated sketch's cream paper transparent, keeps its pencil and trims the margin."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from PIL import Image, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "web_sketches.py"
CREAM = (241, 237, 226)
GRAPHITE = (70, 68, 62)
BOX = (240, 160)  # the small file's 3:2 box
OPAQUE = 150  # the graphite line's opacity at least: it reads as drawn, not faded
STILL_DARK = 80  # its colour, every channel under this: laid over the paper it keeps its pencil tone


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("web_sketches", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


web_sketches = load_script()


def test_the_paper_becomes_transparent_and_the_pencil_stays_trimmed_to_its_box(tmp_path: Path) -> None:
    source, output = tmp_path / "boat.png", tmp_path / "boat-240.webp"
    image = Image.new("RGB", (1200, 1200), CREAM)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1199, 8), fill=(238, 234, 223))  # a shade darker along the top, as a generated paper is
    draw.rectangle((300, 450, 900, 750), outline=GRAPHITE, width=24)  # the drawing, with a wide margin around it
    image.save(source)

    assert web_sketches.main(["--input", str(source), "--output", str(output), "--width", "240"]) == 0

    with Image.open(output) as result:
        sketch = result.convert("RGBA")
    # trimmed to the drawing and fitted into the 240 x 160 box: the 2:1 drawing fills its width
    assert sketch.width == BOX[0]
    assert sketch.height < BOX[1]
    middle = (sketch.width // 2, sketch.height // 2)
    assert sketch.getpixel(middle)[3] == 0  # the paper inside the drawing is transparent too
    # the top line, a small margin below the trimmed edge, stays opaque and dark
    edge = max((sketch.getpixel((sketch.width // 2, y)) for y in range(20)), key=lambda pixel: pixel[3])
    assert edge[3] > OPAQUE, edge
    assert max(edge[:3]) < STILL_DARK, edge
    assert sketch.getpixel((sketch.width // 2, 0))[3] == 0  # above it, the margin kept
