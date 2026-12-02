"""`site_paper.py` turns a generated image's flat cream background white and keeps the pencil drawn on it."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "site_paper.py"
CREAM = (241, 237, 226)
GRAPHITE = (70, 68, 62)
WHITE_ENOUGH = 250  # every channel at least this: multiplied onto the paper, no square shows
STILL_DARK = 110  # the stroke keeps its pencil tone


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("site_paper", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


site_paper = load_script()


def fixture(path: Path) -> None:
    """Draw a generated image in small: a cream background a little uneven at the edges, a pencil stroke across it."""
    image = Image.new("RGB", (200, 160), CREAM)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 199, 3), fill=(238, 234, 223))  # a shade darker along the top
    draw.line((20, 80, 180, 80), fill=GRAPHITE, width=6)
    image.save(path)


def test_the_background_turns_white_and_the_pencil_stays(tmp_path: Path) -> None:
    source, output = tmp_path / "desk.png", tmp_path / "desk.webp"
    fixture(source)

    assert site_paper.main(["--input", str(source), "--output", str(output)]) == 0

    with Image.open(output) as result:
        image = result.convert("RGB")
    for point in [(0, 0), (199, 0), (0, 159), (199, 159), (100, 1), (100, 140)]:
        assert min(image.getpixel(point)) >= WHITE_ENOUGH, point
    stroke = image.getpixel((100, 80))
    assert max(stroke) < STILL_DARK, stroke


def test_an_lfs_pointer_is_refused_with_its_cause(tmp_path: Path) -> None:
    source = tmp_path / "logomark.png"
    source.write_text("version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="git lfs pull"):
        site_paper.main(["--input", str(source), "--output", str(tmp_path / "logomark.webp")])
