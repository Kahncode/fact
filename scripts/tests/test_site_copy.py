"""
The landing page's honesty rules on its words (`docs/spec/20-site.md`, `docs/brand/voice.md`).

"Software factory" is said once, in the hero's tagline; the founder's only trace is the footer's credit line. The
copy is in `site/src/content/`; the components, pages and scripts must not write either themselves.
"""

import re
from pathlib import Path

SITE = Path(__file__).resolve().parents[2] / "site" / "src"
CONTENT = SITE / "content"
# The sample widgets' words show on the page too; `data/` holds only links and figures.
CODE = ("components", "pages", "layouts", "lib", "scripts", "samples")


def mentions(pattern: str) -> dict[str, list[str]]:
    """Map each file of the site's copy and code to its lines matching `pattern` (ignoring case)."""
    found: dict[str, list[str]] = {}
    files = list(CONTENT.rglob("*.md*")) + [f for folder in CODE for f in (SITE / folder).rglob("*") if f.is_file()]
    for path in files:
        lines = [
            line for line in path.read_text(encoding="utf-8").splitlines() if re.search(pattern, line, re.IGNORECASE)
        ]
        if lines:
            found[path.relative_to(SITE).as_posix()] = lines
    return found


def test_software_factory_is_said_once_in_the_heros_tagline() -> None:
    assert mentions(r"software factor") == {"content/landing/hero.md": ["title: A software factory for humans."]}


def test_the_founder_appears_only_in_the_footers_credit() -> None:
    assert mentions(r"kahncode") == {"content/landing/footer.md": ["title: Built by Kahncode"]}
