"""
A Markdown file as `fact-markdown` reads it: its lines, which are exempt, and what is over a limit.

The limits are those of docs/spec/standard-workflow.md, Markdown limits: constants, with no option. Lengths count
characters without the line ending, so a CRLF checkout reads as an LF one.
"""

import re
from dataclasses import dataclass

from markdown_it import MarkdownIt

LINE_LIMIT = 120
TABLE_ROW_LIMIT = 600
FILE_LIMIT = 36_000  # 300 lines of 120

BOM = "\ufeff"
_LINE_END = re.compile(r"(\r\n|\r|\n)")  # the endings Markdown reads as one
# indent, quote markers and list markers before a line's text
_PREFIX = re.compile(r"^(?:[ \t]|>|(?:[-+*]|\d{1,9}[.)])(?=[ \t]))*")
# one link: inline, reference or angle-bracketed, with the punctuation that closes its sentence
_LINK = re.compile(
    r"(?:!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]"
    r"(?:\((?:[^()\s]|\([^()\s]*\))*(?:\s+\"[^\"]*\")?\)|\[[^\[\]]*\])"
    r"|<[^<>\s]+>)[.,;:!?]*"
)


def prefix_of(line: str) -> str:
    """Return the indent and the quote and list markers before a line's text, "" without any."""
    found = _PREFIX.match(line)
    return found.group() if found else ""


def parser() -> MarkdownIt:
    """Return CommonMark with tables, where a line break inside a paragraph renders as the space it shows as."""
    markdown = MarkdownIt("commonmark").enable("table")
    markdown.add_render_rule("softbreak", lambda *_args: " ")
    return markdown


@dataclass
class Document:
    """A file's lines and their endings, apart, with the byte order mark it may start with."""

    lines: list[str]
    endings: list[str]  # one per line, "" for a last line without one
    bom: str = ""

    @classmethod
    def parse(cls, text: str) -> Document:
        bom = BOM if text.startswith(BOM) else ""
        parts = _LINE_END.split(text.removeprefix(BOM))
        lines, endings = parts[::2], [*parts[1::2], ""]
        if lines[-1] == "":  # the text ends with a line ending, or is empty
            del lines[-1], endings[-1]
        return cls(lines, endings, bom)

    def text(self) -> str:
        return self.bom + "".join(line + end for line, end in zip(self.lines, self.endings, strict=True))

    def front_matter(self) -> int:
        """Return how many lines the YAML front matter takes, its two markers included; 0 without one."""
        if not self.lines or self.lines[0].rstrip() != "---":
            return 0
        closing = (number for number, line in enumerate(self.lines[1:], 2) if line.rstrip() in {"---", "..."})
        return next(closing, 0)

    def markdown(self) -> str:
        """Return the text Markdown reads, front matter left blank so that line numbers stay."""
        skip = self.front_matter()
        return "\n".join([""] * skip + self.lines[skip:])


@dataclass(frozen=True)
class Blocks:
    """The indexes of the lines in each sort of block that decides a line's limit."""

    code: frozenset[int]
    tables: frozenset[int]
    paragraphs: frozenset[int]


def blocks(document: Document) -> Blocks:
    found: dict[str, set[int]] = {"fence": set(), "code_block": set(), "table_open": set(), "paragraph_open": set()}
    for token in parser().parse(document.markdown()):
        if token.type in found and token.map:
            found[token.type].update(range(*token.map))
    code = found["fence"] | found["code_block"] | set(range(document.front_matter()))
    return Blocks(frozenset(code), frozenset(found["table_open"]), frozenset(found["paragraph_open"]))


def is_unbreakable(line: str) -> bool:
    """Tell whether a line holds a single word or link after its indent and list or quote markers."""
    text = line[len(prefix_of(line)) :].strip()
    return len(text.split()) <= 1 or _LINK.fullmatch(text) is not None


def long_lines(document: Document) -> list[tuple[int, int]]:
    """Return each line over its limit: its index and that limit."""
    found = blocks(document)
    over = []
    for index, line in enumerate(document.lines):
        limit = TABLE_ROW_LIMIT if index in found.tables else LINE_LIMIT
        if len(line) <= limit or index in found.code or (index not in found.tables and is_unbreakable(line)):
            continue
        over.append((index, limit))
    return over


def problems(path: str, text: str) -> list[str]:
    """Return what is over a limit in the file `path` holding `text`, one line each."""
    document = Document.parse(text)
    found = [
        f"{path}:{index + 1}: {len(document.lines[index])} characters (limit {limit})"
        for index, limit in long_lines(document)
    ]
    size = sum(map(len, document.lines))
    if size > FILE_LIMIT:
        found.append(f"{path}: {size} characters (limit {FILE_LIMIT})")
    return found
