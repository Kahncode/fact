# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=13.0.0"]
# ///
"""
Turn the empty states' generated pencil drawings into the transparent `.webp` files the web app shows.

Each original (`web/public/brand/sketches/<name>.png` or `.jpg`, `README.md` there) is a pencil drawing on a flat cream
background. This whitens that background (`site_paper.py`'s measure), turns white into transparency so only the pencil
and the sage accent stay (colour to alpha: each pixel keeps the colour that, laid over white, gives the original back),
trims the empty margin around the drawing, and writes it in two sizes beside the original: `<name>-240.webp` and
`<name>-480.webp`, fitted into the sketch's 3:2 box at the two sizes `Sketch` shows it (`web/src/components/sketches.tsx`)
at twice their CSS pixels. The app paints them on its own paper, so no square shows around them.

`uv run scripts/web_sketches.py` after adding or changing an original (the files it writes are committed); an output
newer than its source is kept, `--force` rewrites them all. `--input` and `--output` do one file at one `--width`.
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageMath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from site_paper import ROOT, SOURCES, is_lfs_pointer, whiten

SKETCHES = ROOT / "web" / "public" / "brand" / "sketches"
# The widths written, in a 3:2 box: twice the small sketch (120 x 80 CSS px) and twice the large one (240 x 160).
WIDTHS = (240, 480)
# Opacity under this (of 255) is the paper's own grain or an uneven tint, not pencil: it becomes fully transparent.
GRAIN = 18
# The margin kept around the trimmed drawing, as a share of its longer side.
MARGIN = 0.04


def to_alpha(image: Image.Image) -> Image.Image:
    """Make the whitened paper transparent: alpha from how far a pixel is from white, colour unmixed from white."""
    rgb = whiten(image)
    red, green, blue = rgb.split()
    # The opacity a pixel needs over white: 255 minus its lightest channel's distance from white, i.e. its min channel.
    coverage = ImageChops.invert(ImageChops.darker(red, ImageChops.darker(green, blue)))
    channels = [
        ImageMath.lambda_eval(
            lambda env: env["convert"](255 - (255 - env["float"](env["c"])) * 255 / env["max"](env["a"], 1), "L"),
            c=channel,
            a=coverage,
        )
        for channel in (red, green, blue)
    ]
    alpha = coverage.point([max(0, round((value - GRAIN) * 255 / (255 - GRAIN))) for value in range(256)])
    return Image.merge("RGBA", (*channels, alpha))


def trim(image: Image.Image) -> Image.Image:
    """Crop to the drawing, with a small margin, so it fills its box as the code sketches did."""
    box = image.getchannel("A").getbbox()
    if box is None:
        return image
    left, top, right, bottom = box
    pad = round(max(right - left, bottom - top) * MARGIN)
    return image.crop(
        (max(0, left - pad), max(0, top - pad), min(image.width, right + pad), min(image.height, bottom + pad)),
    )


def convert(source: Path, output: Path, width: int) -> None:
    if is_lfs_pointer(source):
        message = f"{source} is a git LFS pointer: fetch the LFS files (git lfs pull) first"
        raise SystemExit(message)
    with Image.open(source) as image:
        result = trim(to_alpha(image))
    result.thumbnail((width, width * 2 // 3), Image.Resampling.LANCZOS)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output, "WEBP", quality=90, alpha_quality=100, method=6)
    print(output.relative_to(ROOT) if output.is_relative_to(ROOT) else output)


def jobs() -> list[tuple[Path, Path, int]]:
    """Each committed original, at each width."""
    return [
        (source, source.with_name(f"{source.stem}-{width}.webp"), width)
        for source in sorted(SKETCHES.iterdir())
        if source.suffix.lower() in SOURCES
        for width in WIDTHS
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--input", type=Path, help="one image to convert (with --output)")
    parser.add_argument("--output", type=Path, help="where to write its .webp")
    parser.add_argument("--width", type=int, default=WIDTHS[-1], help="its 3:2 box's width, in pixels")
    parser.add_argument("--force", action="store_true", help="rewrite every output, even one newer than its source")
    args = parser.parse_args(argv)
    if bool(args.input) != bool(args.output):
        parser.error("--input and --output go together")
    if args.input:
        convert(args.input, args.output, args.width)
        return 0
    for source, output, width in jobs():
        if not args.force and output.exists() and output.stat().st_mtime >= source.stat().st_mtime:
            continue
        convert(source, output, width)
    return 0


if __name__ == "__main__":
    sys.exit(main())
