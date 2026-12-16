"""
The demo snapshot's scrub (`docs/spec/20-site.md`, The demo: scrubbed twice): what a machine and a person leave in text.

`Scrubber.scrub` takes texts and returns them clean, in two layers:

- **Neutral text** for what names the machine: the home folder and the factory's data folder (native and POSIX forms,
  each also JSON-escaped) become `/home/user` and `/data`, the OS user name (a whole word) `user`, the machine's name
  `machine`, a Railway TCP proxy's address `proxy.example.com` and every email address `someone@example.com`.
- **`[scrubbed]`** for a secret, by the rules fact applies everywhere (`fact.core.secrets`: betterleaks, then the exact
  values held, here the factory's `.env` values, each in its encoded forms too).

`Scrubber.findings` is the same search for the final scan, which changes nothing. Counts are kept per rule and per
place (a table's column, a file); a value is never printed or stored.
"""

import json
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values
from fact.core import secrets

HOME_TEXT = "/home/user"
DATA_TEXT = "/data"
USER_TEXT = "user"
MACHINE_TEXT = "machine"
PROXY_TEXT = "proxy.example.com"
EMAIL_TEXT = "someone@example.com"
KEPT_EMAILS = frozenset({EMAIL_TEXT, "git@github.com", "noreply@github.com", "noreply@anthropic.com"})
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PROXY = re.compile(r"[A-Za-z0-9-]+\.proxy\.rlwy\.net(?::\d+)?", re.IGNORECASE)
MIN_USER_LENGTH = 3  # a shorter user or machine name would mangle ordinary text
BATCH_BYTES = 4_000_000  # one betterleaks scan reads at most about this much
_PLAIN = re.compile(r"(?:[A-Za-z]{1,15}|[0-9.]+|true|false)", re.IGNORECASE)  # a setting, not a secret


def held_from_env(path: Path | None) -> dict[str, str]:
    """Return the values of the factory's `.env` that may be secrets: a short plain word, a number or a flag is a setting."""
    if path is None or not path.is_file():
        return {}
    values = {k: v for k, v in dotenv_values(path).items() if v}
    return {f".env {name}": value for name, value in values.items() if not _PLAIN.fullmatch(value.strip())}


def _path_forms(path: Path) -> list[str]:
    native, posix = str(path), path.as_posix()
    forms = {native, posix, json.dumps(native)[1:-1], json.dumps(posix)[1:-1]}
    return sorted((f for f in forms if f not in {"", "/", "."}), key=len, reverse=True)


@dataclass
class Report:
    """What the scrub found, counted by rule and by place; never a value."""

    by_rule: Counter[str] = field(default_factory=Counter)
    by_place: Counter[str] = field(default_factory=Counter)
    left_out: list[str] = field(default_factory=list)  # files left out whole, and why

    def add(self, place: str, rules: Iterable[str]) -> None:
        for rule in rules:
            self.by_rule[rule] += 1
            self.by_place[place] += 1

    def lines(self) -> list[str]:
        out = [f"  {rule}: {n}" for rule, n in sorted(self.by_rule.items())]
        out += [f"  in {place}: {n}" for place, n in sorted(self.by_place.items())]
        return out + [f"  left out: {why}" for why in self.left_out]


@dataclass(frozen=True)
class Cleaned:
    text: str
    rules: tuple[str, ...]  # what was found, one entry per finding
    secret_rules: tuple[str, ...]  # betterleaks' alone (a file with one is left out whole)


class Scrubber:
    def __init__(
        self, *, home: Path, data_dir: Path, user: str | None, held: dict[str, str], machine: str | None = None
    ) -> None:
        self.held = held
        places = [(form, DATA_TEXT, "data folder") for form in _path_forms(data_dir) if form != DATA_TEXT]
        places += [(form, HOME_TEXT, "home folder") for form in _path_forms(home) if form != HOME_TEXT]
        self._paths = [(re.compile(re.escape(form), re.IGNORECASE), text, rule) for form, text, rule in places]
        self._names = [
            (re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", re.IGNORECASE), text, rule)
            for name, text, rule in ((user, USER_TEXT, "user name"), (machine, MACHINE_TEXT, "machine name"))
            if name and len(name) >= MIN_USER_LENGTH
        ]

    def _neutral(self, text: str) -> tuple[str, list[str]]:
        found: list[str] = []
        for pattern, replacement, rule in (*self._paths, *self._names, (PROXY, PROXY_TEXT, "proxy address")):
            text, n = pattern.subn(replacement, text)
            found += [rule] * n

        def email(match: re.Match[str]) -> str:
            if match.group().lower() in KEPT_EMAILS:
                return match.group()
            found.append("email")
            return EMAIL_TEXT

        return EMAIL.sub(email, text), found

    def scrub(self, texts: Sequence[str]) -> list[Cleaned]:
        """Each text with what names the machine made neutral, then its secrets replaced by `[scrubbed]`."""
        neutral = [self._neutral(t) for t in texts]
        out: list[Cleaned] = []
        for batch in _batches([t for t, _ in neutral]):
            out += [
                Cleaned(s.text, (), tuple(f.rule or f"held: {f.held}" for f in s.findings))
                for s in secrets.scrub_texts(batch, self.held)
            ]
        return [
            Cleaned(c.text, (*found, *c.secret_rules), tuple(r for r in c.secret_rules if not r.startswith("held: ")))
            for (_, found), c in zip(neutral, out, strict=True)
        ]

    def findings(self, texts: Sequence[str]) -> list[tuple[str, ...]]:
        """Return what `scrub` would change in each text, as rules; nothing is changed."""
        return [c.rules for c in self.scrub(texts)]


def _batches(texts: list[str]) -> Iterable[list[str]]:
    batch: list[str] = []
    size = 0
    for text in texts:
        if batch and size + len(text) > BATCH_BYTES:
            yield batch
            batch, size = [], 0
        batch.append(text)
        size += len(text)
    if batch:
        yield batch
