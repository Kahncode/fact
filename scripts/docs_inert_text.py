"""
`docs_inert.py`'s check of files other than Python, comments removed: a path naming `docs/` or under it.

TypeScript, JavaScript, JSON, YAML, TOML, CSS, HTML (`src`, `href`), Astro, shell and Dockerfiles, from the file or
the repository root (`../docs/x`, `COPY docs ...`). A glob of the whole folder (`docs/**`, `!docs/**`) only filters it
out; a URL path (`/docs/`, `.../main/docs/spec`) or the bare word `docs` names no file.
"""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePath

DOCS = "docs"

JS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".json", ".jsonc", ".json5"}
HASH_SUFFIXES = {".yaml", ".yml", ".toml", ".sh", ".bash", ".ini", ".cfg"}
# A path token: optional `./` or `../` steps, then `docs` as the first segment, not inside a word, a URL or a module
# name (`/docs/`, `@/lib/docs`, `acme/docs`, `docs.ts`).
PATH_TOKEN = re.compile(r"""(?<![\w.@/\\$-])((?:\.{1,2}/)*)docs(?![\w.-])(/[^\s"'`,;()<>\[\]{}|\\]*)?""")
GLOB_OF_FOLDER = re.compile(r"(/\*{1,2})+/?")


def normal(path: PurePath | str) -> PurePath:
    """Resolve `..` and `.` lexically: the paths need not exist (a check passes with `docs/` deleted)."""
    return PurePath(os.path.normpath(path))


def under_docs(path: PurePath | str, root: Path) -> bool:
    return normal(path).is_relative_to(normal(root / DOCS))


def blank(text: str) -> str:
    """Keep only the newlines of removed text, so line numbers still hold."""
    return re.sub(r"[^\n]", " ", text)


def strip_js(text: str) -> str:
    """Remove `//` and `/* */` comments from JavaScript, TypeScript or JSON(C), keeping strings."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] in "\"'`":
            quote, end = text[i], i + 1
            while end < n and text[end] != quote and (quote == "`" or text[end] != "\n"):
                end += 2 if text[end] == "\\" else 1
            end += 1
            out.append(text[i:end])
        elif text.startswith(("//", "/*"), i):
            end = text.find("\n", i) if text[i + 1] == "/" else text.find("*/", i + 2) + 2
            end = n if end < i + 2 else end
            out.append(blank(text[i:end]))
        else:
            end = i + 1
            out.append(text[i])
        i = end
    return "".join(out)


def strip_css(text: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda match: blank(match.group()), text, flags=re.DOTALL)


def strip_hash(text: str) -> str:
    """Remove `#` comments (YAML, TOML, shell, Dockerfiles): a `#` at a line's start or after a space, outside quotes."""
    lines = []
    for line in text.split("\n"):
        quote, cut = "", len(line)
        for index, char in enumerate(line):
            if quote:
                quote = "" if char == quote else quote
            elif char in "\"'":
                quote = char
            elif char == "#" and (index == 0 or line[index - 1].isspace()):
                cut = index
                break
        lines.append(line[:cut])
    return "\n".join(lines)


def strip_html(text: str) -> str:
    """Keep only what an HTML page loads: its `src` and `href` attribute values."""
    text = re.sub(r"<!--.*?-->", lambda match: blank(match.group()), text, flags=re.DOTALL)
    chars = list(blank(text))
    for match in re.finditer(r"""\b(?:src|href)\s*=\s*("[^"]*"|'[^']*')""", text):
        start, end = match.span(1)
        chars[start:end] = text[start:end]
    return "".join(chars)


def strip_astro(text: str) -> str:
    """Read the frontmatter as TypeScript, the rest as a template."""
    match = re.match(r"---\n.*?\n---\n", text, flags=re.DOTALL)
    return strip_js(match.group()) + strip_html(text[match.end() :]) if match else strip_html(text)


def is_dockerfile(path: Path) -> bool:
    return path.name == "Dockerfile" or path.name.endswith(".Dockerfile") or path.name.startswith("Dockerfile.")


def code_of(path: Path, text: str) -> str | None:
    """Return the file's text with its comments blanked out, or None for a file this check does not read."""
    suffix = path.suffix.lower()
    if suffix in JS_SUFFIXES:
        return strip_js(text)
    if suffix in HASH_SUFFIXES or is_dockerfile(path):
        return strip_hash(text)
    strip = {".css": strip_css, ".html": strip_html, ".htm": strip_html, ".astro": strip_astro}.get(suffix)
    return strip(text) if strip else None


def copy_sources(code: str) -> list[tuple[int, str]]:
    """Return the sources of each COPY and ADD of a Dockerfile, which may name `docs` bare (`COPY docs /srv/docs`)."""
    found = []
    for number, line in enumerate(code.split("\n"), 1):
        words = line.split()
        if words and words[0].upper() in {"COPY", "ADD"}:
            found += [(number, word) for word in words[1:-1] if not word.startswith("--")]
    return found


def is_reference(prefix: str, rest: str | None, file: Path, root: Path) -> bool:
    if not prefix and not rest:
        return False  # the bare word `docs`, not a path
    if rest and GLOB_OF_FOLDER.fullmatch(rest):
        return False  # `docs/**`: the whole folder, as a filter
    relative = f"{prefix}{DOCS}{rest or ''}"
    bases = [file.parent] if prefix else [file.parent, root]
    return any(under_docs(base / relative, root) for base in bases)


def check_text(path: Path, text: str, root: Path) -> dict[int, str]:
    code = code_of(path, text)
    if code is None:
        return {}
    lines: dict[int, str] = {}
    for match in PATH_TOKEN.finditer(code):
        if is_reference(match.group(1), match.group(2), path, root):
            lines.setdefault(code.count("\n", 0, match.start()) + 1, match.group())
    if is_dockerfile(path):
        for number, source in copy_sources(code):
            if under_docs(root / source, root):
                lines.setdefault(number, source)
    return lines
