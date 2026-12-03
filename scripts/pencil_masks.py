# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=13.0.0", "numpy>=2"]
# ///
"""
Split a generated pencil image into two masks the page colours: its line and its accent.

A generated image (the logomark, an illustration, `docs/brand/image-prompts.md`) is three colours: a flat light
background, graphite strokes and one green accent. This writes two masks from it, each white with an alpha channel:
`<stem>-line.webp`, how strongly each pixel is pencil, and `<stem>-accent.webp`, how much of it is the accent. The page
stacks two elements masked by them and fills them with tokens (`--ink`, `--sage`), so the image follows the theme and
any token change, and no background is left to hide.

How: graphite darkens what it is drawn on (a multiply), which keeps a pixel's chromaticity (its green excess over its
luminance), so chromaticity says how much accent lies under a stroke and luminance, against what lies under it, says
how strong the stroke is. The background is measured on the image's border, the accent on its most chromatic pixels.

`uv run scripts/pencil_masks.py --input <image> --output <stem>` writes `<stem>-line.webp` and `<stem>-accent.webp`.
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

# The border the background is measured on, in pixels.
BORDER = 8
# Luminance below which chromaticity is not trusted (a near-black stroke has no measurable hue).
DARK_FLOOR = 0.08
# The accent is the most chromatic thing in the image: its chromaticity is this percentile.
ACCENT_PERCENTILE = 99
# Pixels counted for the accent's luminance: at least this far from the background's chromaticity to the accent's.
ACCENT_CORE = 0.8
# The accent's coverage is smoothed over this window (odd, in pixels), so a dark stroke punches no hole in it,
# then stretched from ACCENT_LOW..ACCENT_LOW + ACCENT_SPAN to 0..1.
ACCENT_SMOOTHING = 5
ACCENT_LOW = 0.15
ACCENT_SPAN = 0.7
# A line opacity below this is paper grain and dropped; the rest is stretched back to 0..1 and lifted by this curve.
GRAIN = 0.06
LINE_CURVE = 0.85
# The longest side written by default: twice the largest size a page shows an image at.
DEFAULT_SIZE = 1200
# Rec. 709 luma weights.
LUMA = (0.2126, 0.7152, 0.0722)


@dataclass(frozen=True)
class Masks:
    line: np.ndarray
    accent: np.ndarray


def border_median(values: np.ndarray) -> float:
    edge = np.concatenate(
        [values[:BORDER].ravel(), values[-BORDER:].ravel(), values[:, :BORDER].ravel(), values[:, -BORDER:].ravel()]
    )
    return float(np.median(edge))


def accent_coverage(chroma: np.ndarray, background: float, accent: float) -> np.ndarray:
    """How much of each pixel is the accent, 0..1, smoothed so strokes over it leave it whole."""
    raw = np.clip((chroma - background) / (accent - background), 0, 1)
    smoothed = Image.fromarray((raw * 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(ACCENT_SMOOTHING))
    coverage = np.asarray(smoothed, dtype=np.float64) / 255
    return np.clip((coverage - ACCENT_LOW) / ACCENT_SPAN, 0, 1)


def split(image: Image.Image) -> Masks:
    """Split a three-colour pencil image into its line and accent masks, each 0..1 per pixel."""
    pixels = np.asarray(image.convert("RGB"), dtype=np.float64) / 255
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    luminance = LUMA[0] * red + LUMA[1] * green + LUMA[2] * blue
    chroma = (green - (red + blue) / 2) / np.maximum(luminance, DARK_FLOOR)

    background_luminance = border_median(luminance)
    background_chroma = border_median(chroma)
    accent_chroma = float(np.percentile(chroma, ACCENT_PERCENTILE))
    if accent_chroma - background_chroma < DARK_FLOOR:
        accent = np.zeros_like(luminance)  # no accent in this image
        accent_luminance = background_luminance
    else:
        core = chroma > background_chroma + ACCENT_CORE * (accent_chroma - background_chroma)
        accent_luminance = float(np.median(luminance[core]))
        accent = accent_coverage(chroma, background_chroma, accent_chroma)

    under = background_luminance + (accent_luminance - background_luminance) * accent
    line = np.clip(1 - luminance / under, 0, 1)
    line = np.clip((line - GRAIN) / (1 - GRAIN), 0, 1) ** LINE_CURVE
    return Masks(line=line, accent=accent)


def mask_image(alpha: np.ndarray) -> Image.Image:
    """White with the mask as its alpha: CSS `mask-image` reads the alpha channel."""
    rgba = np.full((*alpha.shape, 4), 255, dtype=np.uint8)
    rgba[..., 3] = (alpha * 255).round().astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def is_lfs_pointer(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(40).startswith(b"version https://git-lfs")


def convert(source: Path, stem: Path, size: int) -> list[Path]:
    """Write `<stem>-line.webp` and `<stem>-accent.webp` from `source`, its longest side at most `size`."""
    if is_lfs_pointer(source):
        message = f"{source} is a git LFS pointer: fetch the LFS files (git lfs pull) first"
        raise SystemExit(message)
    with Image.open(source) as image:
        rgb = image.convert("RGB")
    rgb.thumbnail((size, size), Image.Resampling.LANCZOS)
    masks = split(rgb)
    stem.parent.mkdir(parents=True, exist_ok=True)
    written = []
    for name, alpha in (("line", masks.line), ("accent", masks.accent)):
        output = stem.with_name(f"{stem.name}-{name}.webp")
        mask_image(alpha).save(output, "WEBP", lossless=True, method=6)
        written.append(output)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--input", type=Path, required=True, help="the generated image")
    parser.add_argument("--output", type=Path, required=True, help="the masks' path without suffix: <stem>")
    parser.add_argument("--size", type=int, default=DEFAULT_SIZE, help="their longest side at most, in pixels")
    args = parser.parse_args(argv)
    for output in convert(args.input, args.output, args.size):
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
