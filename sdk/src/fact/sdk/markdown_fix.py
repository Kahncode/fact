"""
Break a Markdown file's long prose lines at spaces, changing no other line (`fact-markdown --fix`).

Only a paragraph's lines are broken (a list item's and a quote's text are paragraphs). A break is made only where the
next line would not read as a new block, and where the page renders the same with it as without.
"""

import re
from collections.abc import Callable

from fact.sdk.markdown_lines import LINE_LIMIT, Document, blocks, long_lines, parser, prefix_of
from markdown_it import MarkdownIt

# a task box or a GitHub alert mark, and the word after it: CommonMark reads them as text, GitHub as more
_MARK = re.compile(r"\[(?:[ xX]|![A-Za-z]+)\] +\S*")
# text that, starting a line, reads as a list, a heading, a quote, a rule, a fence or a table
_BLOCK_START = re.compile(
    r">|[-+*](?:\s|$)|#{1,6}(?:\s|$)|\d{1,9}[.)](?:\s|$)|=+\s*$|-+\s*$|([-*_])(?:\s*\1){2,}\s*$|```|~~~|\|"
)
_SPACES = re.compile(r"(?<=[^ ]) +(?=[^ ])")


def _continuation(prefix: str) -> str:
    """Return what starts a broken line's next ones: quote markers kept, list markers as spaces of their width."""
    return re.sub(r"[^ \t>]", " ", prefix)


def _candidates(line: str, start: int) -> list[re.Match[str]]:
    """Return the places to break `line` after `start`, best first: the last that fits, then the first beyond."""
    mark = _MARK.match(line, start)
    spaces = list(_SPACES.finditer(line, mark.end() if mark else start))
    fitting = [found for found in spaces if found.start() <= LINE_LIMIT]
    return fitting[::-1] + spaces[len(fitting) :]


def _wrap(line: str, renders_same: Callable[[list[str]], bool]) -> list[str]:
    """Return `line` as the lines it breaks into, or itself where no break is safe."""
    done: list[str] = []
    while len(line) > LINE_LIMIT:
        prefix = prefix_of(line)
        indent = _continuation(prefix)
        for space in _candidates(line, len(prefix)):
            head, rest = line[: space.start()], line[space.end() :]
            if _BLOCK_START.match(rest) is None and renders_same([*done, head, indent + rest]):
                done.append(head)
                line = indent + rest
                break
        else:
            break
    return [*done, line]


def _block_of(markdown: MarkdownIt, source: str, env: dict) -> dict[int, range]:
    """Return, for each line, the top-level block holding it; `env` takes the file's link reference definitions."""
    tops = (token.map for token in markdown.parse(source, env) if token.level == 0 and token.map)
    return {index: range(*lines) for lines in tops for index in range(*lines)}


def _fix_line(markdown: MarkdownIt, block: list[str], index: int, env: dict) -> list[str]:
    """
    Return what `block[index]` breaks into.

    A break is judged by its top-level block's render alone, which holds all it can change, so a long file stays quick.
    """

    def render(new: list[str]) -> str:
        source = "\n".join([*block[:index], *new, *block[index + 1 :]])
        return markdown.render(source, dict(env)).replace("\n", " ")

    rendered = render([block[index]])
    return _wrap(block[index], lambda new: render(new) == rendered)


def fix(text: str) -> str:
    """Return `text` with each prose line over the limit broken, every other line as it was."""
    document = Document.parse(text)
    paragraphs = blocks(document).paragraphs
    long = [index for index, _limit in long_lines(document) if index in paragraphs]
    if not long:
        return text
    markdown, env = parser(), {}
    block_of = _block_of(markdown, document.markdown(), env)
    default_end = next((end for end in document.endings if end), "\n")
    for index in reversed(long):  # from the last, so the earlier indexes stay
        span, ending = block_of[index], document.endings[index]
        block = document.lines[span.start : span.stop]
        new = _fix_line(markdown, block, index - span.start, env)
        document.lines[index : index + 1] = new
        document.endings[index : index + 1] = [ending or default_end] * (len(new) - 1) + [ending]
    return document.text()
