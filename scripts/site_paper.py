# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=13.0.0"]
# ///
"""
Make a generated pencil image's paper disappear into the site's page.

A generated image (the logomark, an illustration, `docs/spec/20-site.md`, Look) is drawn on a flat cream background.
This measures that background on the image's border and scales each channel so it becomes white, then writes a
`.webp` into `site/src/assets/`. The site shows it with `mix-blend-mode: multiply`, so white disappears into the
paper and only the pencil stays: no visible square.

`uv run scripts/site_paper.py` (the site's `pnpm dev` and `pnpm build` run it) writes `site/src/assets/logomark.webp`
from `web/public/brand/logomark.png`, and `site/src/assets/illustrations/<name>.webp` from each committed
`<name>.png` or `.jpg` beside it; an output newer than its source is kept. `--input` and `--output` do one file.
"""

import argparse
import statistics
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
LOGOMARK = ROOT / "web" / "public" / "brand" / "logomark.png"
ASSETS = ROOT / "site" / "src" / "assets"
ILLUSTRATIONS = ASSETS / "illustrations"
SOURCES = (".png", ".jpg", ".jpeg")

# The border the background is measured on, in pixels.
BORDER = 8
# Headroom over the measured level: a background a shade darker than the median still turns white.
HEADROOM = 1.03
# The longest side written: twice the largest size the page shows each at.
LOGOMARK_SIZE = 512
ILLUSTRATION_SIZE = 1200


def background(image: Image.Image) -> tuple[float, float, float]:
    """Measure the background's level per channel: the median of the image's border pixels."""
    width, height = image.size
    strips = (
        (0, 0, width, BORDER),
        (0, height - BORDER, width, height),
        (0, BORDER, BORDER, height - BORDER),
        (width - BORDER, BORDER, width, height - BORDER),
    )
    border = [pixel for box in strips for pixel in image.crop(box).get_flattened_data()]
    return tuple(statistics.median(p[channel] for p in border) for channel in range(3))


def whiten(image: Image.Image) -> Image.Image:
    """Scale each channel so the background's level becomes white; the pencil keeps its tone."""
    rgb = image.convert("RGB")
    table: list[int] = []
    for level in background(rgb):
        scale = 255 * HEADROOM / max(level, 1)
        table += [min(255, round(value * scale)) for value in range(256)]
    return rgb.point(table)


def is_lfs_pointer(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(40).startswith(b"version https://git-lfs")


def convert(source: Path, output: Path, size: int) -> None:
    if is_lfs_pointer(source):
        message = f"{source} is a git LFS pointer: fetch the LFS files (git lfs pull) first"
        raise SystemExit(message)
    with Image.open(source) as image:
        result = whiten(image)
    result.thumbnail((size, size), Image.Resampling.LANCZOS)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output, "WEBP", quality=90, method=6)
    print(output.relative_to(ROOT) if output.is_relative_to(ROOT) else output)


def jobs() -> list[tuple[Path, Path, int]]:
    """Every image the site shows: the logomark, then each committed illustration."""
    found = [(LOGOMARK, ASSETS / "logomark.webp", LOGOMARK_SIZE)]
    if ILLUSTRATIONS.is_dir():
        found += [
            (source, source.with_suffix(".webp"), ILLUSTRATION_SIZE)
            for source in sorted(ILLUSTRATIONS.iterdir())
            if source.suffix.lower() in SOURCES
        ]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--input", type=Path, help="one image to convert (with --output)")
    parser.add_argument("--output", type=Path, help="where to write its .webp")
    parser.add_argument("--size", type=int, default=ILLUSTRATION_SIZE, help="its longest side at most, in pixels")
    args = parser.parse_args(argv)
    if bool(args.input) != bool(args.output):
        parser.error("--input and --output go together")
    if args.input:
        convert(args.input, args.output, args.size)
        return 0
    for source, output, size in jobs():
        if output.exists() and output.stat().st_mtime >= source.stat().st_mtime:
            continue
        convert(source, output, size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
