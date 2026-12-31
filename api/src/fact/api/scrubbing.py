"""
Database text is scrubbed before it is stored (`docs/spec/secrets.md`, Secrets are scrubbed on write).

`listen(session_class, held)` hooks the API's sessions (`fact.api.events.session_class`): before each flush, every
column of `SCRUBBED` that a new or changed row sets (the text of a JSON value, each string in it) goes through
`fact.core.secrets.scrub` with the secrets the process holds, so no route forgets and a person's text is stored
scrubbed, never refused. The strings of one flush share one scan. A text column's length still holds: a scrubbed text
longer than its column is cut to it. `EXEMPT` (`fact.api.exempt_columns`) names every other text and JSON column with why it needs
none; `api/tests/test_scrubbing.py` fails on a column in neither. A bulk `UPDATE` bypasses the hook: none sets these columns.
"""

from collections.abc import Iterable
from typing import Any

from fact.api.exempt_columns import EXEMPT
from fact.api.scrubbed_columns import SCRUBBED
from fact.core.secrets import Held, scrub
from sqlalchemy import JSON, String, event, inspect
from sqlalchemy.orm import Session, UOWTransaction

_SEPARATOR = "\n\x00fact-scrub-separator\x00\n"  # between the strings of one flush, scanned at once


def is_text(column: Any) -> bool:  # noqa: ANN401 - a SQLAlchemy column of any type
    """Whether a column holds text or JSON: what the scrubbed and exempt lists must cover."""
    return isinstance(column.type, String | JSON)


def unlisted(columns: Iterable[Any]) -> list[str]:
    """Return `table.column` of each text or JSON column in neither `SCRUBBED` nor `EXEMPT`."""
    names = (f"{c.table.name}.{c.name}" for c in columns if is_text(c))
    return sorted(name for name in names if name not in SCRUBBED and name not in EXEMPT)


def _strings(value: Any, out: list[str]) -> None:  # noqa: ANN401 - a column's value
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict | list | tuple):
        for item in value.values() if isinstance(value, dict) else value:
            _strings(item, out)


def _replaced(value: Any, scrubbed: Iterable[str]) -> Any:  # noqa: ANN401 - a column's value
    """`value` with its strings, in `_strings` order, taken from `scrubbed`."""
    it = iter(scrubbed)

    def walk(v: Any) -> Any:  # noqa: ANN401
        if isinstance(v, str):
            return next(it)
        if isinstance(v, dict):
            return {k: walk(item) for k, item in v.items()}
        if isinstance(v, list | tuple):
            return [walk(item) for item in v]
        return v

    return walk(value)


def scrub_all(texts: list[str], held: Held) -> list[str]:
    """Each text scrubbed, in one scan when no finding crosses the separator, else one scan each."""
    if not any(texts):
        return texts
    joined = scrub(_SEPARATOR.join(texts), held).text.split(_SEPARATOR)
    return joined if len(joined) == len(texts) else [scrub(t, held).text if t else t for t in texts]


def _pending(session: Session) -> list[tuple[object, str, Any]]:
    """Each (row, attribute, value) of a scrubbed column a new or changed row sets."""
    found = []
    for row in (*session.new, *session.dirty):
        state = inspect(row)
        table = getattr(state.mapper.local_table, "name", None)
        for column in state.mapper.columns:
            if f"{table}.{column.name}" not in SCRUBBED:
                continue
            attr = state.mapper.get_property_by_column(column).key
            if attr in state.unloaded:  # not set by this flush: reading a deferred one would load it, or raise
                continue
            value = getattr(row, attr)
            if value is not None and (row in session.new or state.attrs[attr].history.has_changes()):
                found.append((row, attr, value))
    return found


def _fitted(row: object, attr: str, value: Any) -> Any:  # noqa: ANN401
    length = getattr(inspect(row).mapper.columns[attr].type, "length", None)
    return value[:length] if isinstance(value, str) and length else value


def listen(session_class: type[Session], held: Held) -> None:
    """Scrub, before every flush of `session_class`'s sessions, the `SCRUBBED` columns new or changed rows set."""

    def before_flush(session: Session, _flush: UOWTransaction, _instances: object) -> None:
        pending = _pending(session)
        strings: list[list[str]] = []
        for _, _, value in pending:
            strings.append([])
            _strings(value, strings[-1])
        scrubbed = iter(scrub_all([s for each in strings for s in each], held))
        for (row, attr, value), each in zip(pending, strings, strict=True):
            new = [next(scrubbed) for _ in each]
            if new != each:
                setattr(row, attr, _fitted(row, attr, _replaced(value, new)))

    event.listen(session_class, "before_flush", before_flush)
