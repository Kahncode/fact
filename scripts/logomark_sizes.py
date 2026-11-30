# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""
Write the header's logomark at the sizes it is shown, downscaled with Lanczos.

A browser shrinking the 1024 px source to a 52-96 px cell aliases its pencil lines; these files are what the header's
`srcset` serves instead. Run `uv run scripts/logomark_sizes.py` after changing `web/public/brand/logomark.png`.
"""

from pathlib import Path

from PIL import Image

BRAND = Path(__file__).resolve().parent.parent / "web" / "public" / "brand"
SIZES = (64, 96, 128, 192, 288)


def main() -> None:
    with Image.open(BRAND / "logomark.png") as source:
        image = source.convert("RGB")
        for size in SIZES:
            out = BRAND / f"logomark-{size}.png"
            image.resize((size, size), Image.Resampling.LANCZOS, reducing_gap=3.0).save(out, optimize=True)
            print(out.relative_to(BRAND.parent.parent.parent))


if __name__ == "__main__":
    main()
