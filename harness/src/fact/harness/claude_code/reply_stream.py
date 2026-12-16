r"""
The text of a structured answer's `reply` as it is written: decoded from the answer's partial JSON, delta by delta.

Claude Code's `--json-schema` makes the answer the input of its `StructuredOutput` tool call, which the main session's
partial messages carry as `input_json_delta` pieces of JSON. `ReplyStream` reads them in order and returns, for each,
the decoded text it adds to the top-level `reply` string and nothing of the other fields; an escape (`\n`, `\u00e9`)
or a surrogate pair split between pieces is decoded once it is whole.
"""

_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_UNICODE_ESCAPE = 6  # `\uXXXX`
REPLY_FIELD = "reply"


def _high(code: int) -> bool:
    return 0xD800 <= code <= 0xDBFF  # noqa: PLR2004 - the high surrogates


def _low(code: int) -> bool:
    return 0xDC00 <= code <= 0xDFFF  # noqa: PLR2004 - the low surrogates


class ReplyStream:
    """One answer's partial JSON, read piece by piece for its top-level `reply` string."""

    def __init__(self, field: str = REPLY_FIELD) -> None:
        self._field = field
        self._depth = 0  # objects and arrays open around the next character
        self._expect_key = False  # the next string at depth 1 is a key
        self._key = ""  # the last key read at depth 1
        self._string: str | None = None  # the string being read: "key", "reply" or "other"
        self._buffer = ""  # the key read so far
        self._escape = ""  # an escape begun and not whole yet, its backslash included
        self._high = ""  # a high surrogate waiting for its low one

    def feed(self, piece: str) -> str:
        """Return the decoded text `piece` adds to the reply; "" when it adds none."""
        out: list[str] = []
        for char in piece:
            if self._string is not None:
                self._in_string(char, out)
            else:
                self._outside(char)
        return "".join(out)

    def _outside(self, char: str) -> None:
        if char in "{[":
            self._depth += 1
            self._expect_key = self._depth == 1 and char == "{"
        elif char in "}]":
            self._depth -= 1
        elif self._depth == 1 and char == ",":
            self._expect_key = True
        elif char == '"':
            if self._depth == 1 and self._expect_key:
                self._string, self._buffer = "key", ""
            elif self._depth == 1 and self._key == self._field:
                self._string = "reply"
            else:
                self._string = "other"

    def _in_string(self, char: str, out: list[str]) -> None:
        if self._escape:
            self._escape += char
            if self._escape[1] != "u":
                self._emit(_ESCAPES.get(char, char), out)
            elif len(self._escape) == _UNICODE_ESCAPE:
                digits = self._escape[2:]
                try:
                    self._emit(chr(int(digits, 16)), out)
                except ValueError:  # not JSON: keep it as written
                    self._emit(self._escape, out)
            else:
                return
            self._escape = ""
        elif char == "\\":
            self._escape = char
        elif char == '"':
            self._end(out)
        else:
            self._emit(char, out)

    def _end(self, out: list[str]) -> None:
        if self._high:
            self._text("�", out)  # a high surrogate whose low one never came
            self._high = ""
        if self._string == "key":
            self._key, self._expect_key = self._buffer, False
        self._string = None

    def _emit(self, char: str, out: list[str]) -> None:
        """Take one decoded character, pairing surrogates: a lone one becomes U+FFFD, as UTF-8 cannot hold it."""
        code = ord(char) if len(char) == 1 else -1
        if self._high:
            high, self._high = self._high, ""
            if code != -1 and _low(code):
                self._text(chr(0x10000 + ((ord(high) - 0xD800) << 10) + (code - 0xDC00)), out)
                return
            self._text("�", out)
        if code != -1 and _high(code):
            self._high = char
        elif code != -1 and _low(code):
            self._text("�", out)
        else:
            self._text(char, out)

    def _text(self, text: str, out: list[str]) -> None:
        if self._string == "key":
            self._buffer += text
        elif self._string == "reply":
            out.append(text)
