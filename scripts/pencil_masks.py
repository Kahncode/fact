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

`uv run scripts/pencil_masks.py` makes every mask from every source (`docs/spec/20-site.md`, Illustrations): each
source under `brand/pencil/` (`logomark.png`, `illustrations/<name>.png`, `sketches/<name>.png`; `.jpg` too) gives
`<name>-line.webp` and `<name>-accent.webp` in each place that shows it: the logomark in `web/public/brand/pencil/` and
`site/src/assets/pencil/`, an illustration in the site's, a sketch in the app's. An illustration's masks are framed: cut to the
drawing plus a small margin, as the generated canvas carries wide empty margins of no reliable size, so the page lays
each one out by what it draws. Only a mask that is missing or no longer
matches its source is written, and a mask whose source is gone is deleted. `--check` writes nothing and fails naming each
missing, stale or orphaned mask (CI); `--hook` writes them and fails when it changed one, so the commit is made again
with them (the pre-commit hook). `--input <image> --output <stem>` writes one image's masks.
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
# The accent is the most chromatic thing in the image: the pixels this far above the background's chromaticity (paper
# grain stays under 0.02, the accent's strokes are 0.08 and more above it), at least ACCENT_MIN_SHARE of the image, else
# it has none; its chromaticity is their ACCENT_PERCENTILE. Measured among those pixels alone, so a small accent (a
# coffee's steam, a few ticks) is found as surely as a large one.
ACCENT_THRESHOLD = 0.05
ACCENT_MIN_SHARE = 0.001
ACCENT_PERCENTILE = 90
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
# Each source's longest side, at most twice the largest it is shown at: the logomark at 190 px in the site's hero (96 px
# in the app's header), an illustration in a box at most 600 px high, a sketch at most 384 px high (its large 576 x 384 box).
LOGOMARK_SIZE = 384
ILLUSTRATION_SIZE = 1200
SKETCH_SIZE = 768
# Framing an illustration: a row or column is part of the drawing when more than CROP_MIN_PIXELS of its pixels are above
# CROP_THRESHOLD in either mask (a stray speck of grain is not), and the drawing keeps CROP_MARGIN of its longest side
# around it.
CROP_THRESHOLD = 0.1
CROP_MIN_PIXELS = 3
CROP_MARGIN = 0.03
# A stored mask matches what its source gives when no alpha differs by more than this (of 255): another platform's
# floating point or WebP decoder never moves it further, a changed source or script always does.
MATCH_TOLERANCE = 2
# Where the sources are, and where their masks go, from the repository's root.
ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = Path("brand/pencil")
APP_MASKS = Path("web/public/brand/pencil")
SITE_MASKS = Path("site/src/assets/pencil")
SOURCE_SUFFIXES = (".png", ".jpg", ".jpeg")
FIX_COMMAND = "uv run scripts/pencil_masks.py"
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
    candidates = chroma[chroma > background_chroma + ACCENT_THRESHOLD]
    if candidates.size < ACCENT_MIN_SHARE * chroma.size:
        accent = np.zeros_like(luminance)  # no accent in this image
        accent_luminance = background_luminance
    else:
        accent_chroma = float(np.percentile(candidates, ACCENT_PERCENTILE))
        core = chroma > background_chroma + ACCENT_CORE * (accent_chroma - background_chroma)
        accent_luminance = float(np.median(luminance[core]))
        accent = accent_coverage(chroma, background_chroma, accent_chroma)

    under = background_luminance + (accent_luminance - background_luminance) * accent
    line = np.clip(1 - luminance / under, 0, 1)
    line = np.clip((line - GRAIN) / (1 - GRAIN), 0, 1) ** LINE_CURVE
    return Masks(line=line, accent=accent)


def frame(masks: Masks) -> Masks:
    """Cut both masks to the drawing's bounds plus a margin; an image with nothing drawn is left whole."""
    drawn = np.maximum(masks.line, masks.accent) > CROP_THRESHOLD
    rows = np.flatnonzero(drawn.sum(axis=1) > CROP_MIN_PIXELS)
    cols = np.flatnonzero(drawn.sum(axis=0) > CROP_MIN_PIXELS)
    if rows.size == 0 or cols.size == 0:
        return masks
    margin = round(CROP_MARGIN * max(rows[-1] - rows[0], cols[-1] - cols[0]))
    top, bottom = max(0, rows[0] - margin), min(drawn.shape[0], rows[-1] + 1 + margin)
    left, right = max(0, cols[0] - margin), min(drawn.shape[1], cols[-1] + 1 + margin)
    return Masks(line=masks.line[top:bottom, left:right], accent=masks.accent[top:bottom, left:right])


def mask_image(alpha: np.ndarray) -> Image.Image:
    """White with the mask as its alpha: CSS `mask-image` reads the alpha channel."""
    rgba = np.full((*alpha.shape, 4), 255, dtype=np.uint8)
    rgba[..., 3] = (alpha * 255).round().astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def is_lfs_pointer(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(40).startswith(b"version https://git-lfs")


def render(source: Path, size: int, *, framed: bool = False) -> dict[str, Image.Image]:
    """Split `source` into its masks by suffix (`line`, `accent`), its longest side at most `size`, framed if asked."""
    if is_lfs_pointer(source):
        message = f"{source} is a git LFS pointer: fetch the LFS files (git lfs pull) first"
        raise SystemExit(message)
    with Image.open(source) as image:
        rgb = image.convert("RGB")
    rgb.thumbnail((size, size), Image.Resampling.LANCZOS)
    masks = frame(split(rgb)) if framed else split(rgb)
    return {"line": mask_image(masks.line), "accent": mask_image(masks.accent)}


def save(mask: Image.Image, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    mask.save(output, "WEBP", lossless=True, method=6)


def convert(source: Path, stem: Path, size: int) -> list[Path]:
    """Write `<stem>-line.webp` and `<stem>-accent.webp` from `source`, its longest side at most `size`."""
    written = []
    for name, mask in render(source, size).items():
        output = stem.with_name(f"{stem.name}-{name}.webp")
        save(mask, output)
        written.append(output)
    return written


@dataclass(frozen=True)
class Job:
    """One source, the folders its masks go to, their longest side and whether they are framed to the drawing."""

    source: Path
    folders: tuple[Path, ...]
    size: int
    framed: bool = False


def sources(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.iterdir() if path.suffix.lower() in SOURCE_SUFFIXES)


def jobs(root: Path = ROOT) -> list[Job]:
    """Every source under `brand/pencil/` and where its masks go."""
    brand = root / SOURCE_DIR
    app, site = root / APP_MASKS, root / SITE_MASKS
    found = [Job(source, (app, site), LOGOMARK_SIZE) for source in sources(brand) if source.stem == "logomark"]
    found += [Job(source, (site,), ILLUSTRATION_SIZE, framed=True) for source in sources(brand / "illustrations")]
    found += [Job(source, (app,), SKETCH_SIZE) for source in sources(brand / "sketches")]
    return found


def matches(mask: Image.Image, output: Path) -> bool:
    """Whether the stored mask at `output` is `mask`, within the tolerance of another platform's arithmetic."""
    with Image.open(output) as stored:
        if stored.size != mask.size or "A" not in stored.getbands():
            return False
        alpha = np.asarray(stored.getchannel("A"), dtype=np.int16)
    return int(np.abs(alpha - np.asarray(mask.getchannel("A"), dtype=np.int16)).max()) <= MATCH_TOLERANCE


def sync(root: Path = ROOT, *, write: bool) -> list[str]:
    """Bring every mask in line with its source (or, without `write`, only say what is not): one line per mask."""
    problems: list[str] = []
    expected: set[Path] = set()
    for job in jobs(root):
        for name, mask in render(job.source, job.size, framed=job.framed).items():
            for folder in job.folders:
                output = folder / f"{job.source.stem}-{name}.webp"
                expected.add(output)
                state = "missing" if not output.exists() else None if matches(mask, output) else "stale"
                if state is None:
                    continue
                problems.append(f"{output.relative_to(root).as_posix()}: {state}")
                if write:
                    save(mask, output)
    for folder in (root / APP_MASKS, root / SITE_MASKS):
        for output in sorted(folder.glob("*.webp")) if folder.is_dir() else []:
            if output not in expected:
                problems.append(f"{output.relative_to(root).as_posix()}: orphaned (its source is gone)")
                if write:
                    output.unlink()
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--input", type=Path, help="one generated image (with --output)")
    parser.add_argument("--output", type=Path, help="its masks' path without suffix: <stem>")
    parser.add_argument("--size", type=int, default=DEFAULT_SIZE, help="their longest side at most, in pixels")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)  # the repository: tests use another
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="write nothing; fail on a missing, stale or orphaned mask")
    mode.add_argument("--hook", action="store_true", help="write the masks; fail when one changed (pre-commit)")
    args = parser.parse_args(argv)
    if bool(args.input) != bool(args.output):
        parser.error("--input and --output go together")
    if args.input:
        if args.check or args.hook:
            parser.error("--check and --hook make every mask: leave out --input")
        for output in convert(args.input, args.output, args.size):
            print(output)
        return 0
    problems = sync(args.root, write=not args.check)
    for problem in problems:
        print(problem)
    if problems and args.check:
        print(f"The pencil masks do not match their sources: run `{FIX_COMMAND}` and commit them.", file=sys.stderr)
        return 1
    if problems and args.hook:
        print("The pencil masks above changed: add them and commit again.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
