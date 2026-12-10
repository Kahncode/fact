"""
Find and scrub secrets in a text (`docs/spec/19-cloud.md`, Secrets are scrubbed on write).

Two layers. **betterleaks**, the pinned binary (`fact.core.betterleaks`), one `betterleaks stdin` per call with fact's
config (`betterleaks.toml`: the default rules plus fact's own tokens), never a repository's config, ignore file or
`betterleaks:allow` comment, never validated with a vendor. Then **the exact values of the secrets the process holds**
(`held`, name to value: `held_from_settings`, plus what a runner adds for a run), each also base64-encoded, percent-
encoded and JSON-escaped, longest first; one under `MIN_SECRET_LENGTH` is skipped, a PEM gives each line but `-----`s.

`scan(text, held)` lists the findings (`scrub` replaces each with `MARKER`, `scrub_texts` several texts in one scan, each
finding's line its own text's; `find_held` is the held layer alone, a push's check), naming the rule or held secret and
the line, never the value; a failure raises `SecretsError`. `process_held()`: what this process holds, read once.
`scrub_held(text, held)` is the held layer's scrub, for a runner's hot path: each line a harness command writes,
scrubbed of the secrets the command was given; `scrub_held_head` its piece of a text more pieces follow (a streamed reply).
"""

import base64
import functools
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from fact.core import betterleaks
from fact.core.local_auth import read_local_token
from fact.core.settings import Settings, get_settings

MARKER = "[scrubbed]"
MIN_SECRET_LENGTH = 8  # a shorter exact value is never used: it would mangle ordinary text
CONFIG = Path(__file__).with_name("betterleaks.toml")
SCAN_TIMEOUT_S = 120
_ENV_CONFIG = ("BETTERLEAKS_", "GITLEAKS_")  # a config named in the environment would replace ours

type Held = Mapping[str, str]  # a held secret's name ("GitHub App key") to its value


class SecretsError(RuntimeError):
    """A text could not be scanned."""


@dataclass(frozen=True)
class Finding:
    """A secret found on `line` (1-based): by betterleaks' `rule`, or the held secret named `held`."""

    line: int
    rule: str | None = None
    held: str | None = None

    def __str__(self) -> str:  # noqa: D105
        return f"line {self.line}: {self.rule or self.held}"


@dataclass(frozen=True)
class Scrubbed:
    """The text with every finding replaced by `MARKER`, and the findings."""

    text: str
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class _Hit:
    start: int  # byte offsets in the UTF-8 text, end excluded
    end: int
    finding: Finding


def scan(text: str, held: Held) -> list[Finding]:
    """Every secret in `text`, betterleaks' findings first, then the held secrets'."""
    return [hit.finding for hit in _hits(_encode(text), held)]


def scrub(text: str, held: Held) -> Scrubbed:
    """`text` with each secret found replaced by `MARKER`, and the findings."""
    data = _encode(text)
    return _scrubbed(data, _hits(data, held))


_SEPARATOR = b"\n\n"  # between the texts of one scan: a blank line, which no rule's secret runs across


def scrub_texts(texts: Sequence[str], held: Held) -> list[Scrubbed]:
    """Each of `texts` scrubbed as `scrub` would, in one scan; each finding's line counts from its own text's start."""
    if not texts:
        return []
    chunks = [_encode(text) for text in texts]
    data = _SEPARATOR.join(chunks)
    hits = _hits(data, held)
    out: list[Scrubbed] = []
    offset = 0
    for chunk in chunks:
        end = offset + len(chunk)
        local = []
        for hit in hits:
            start, stop = max(hit.start, offset) - offset, min(hit.end, end) - offset
            if start < stop:  # a hit across the separator scrubs its part on each side
                line = chunk.count(b"\n", 0, start) + 1
                local.append(_Hit(start, stop, replace(hit.finding, line=line)))
        out.append(_scrubbed(chunk, local))
        offset = end + len(_SEPARATOR)
    return out


def _scrubbed(data: bytes, hits: list[_Hit]) -> Scrubbed:
    out, cursor = bytearray(), 0
    for start, end in _merged(hits):
        out += data[cursor:start] + MARKER.encode()
        cursor = end
    out += data[cursor:]
    return Scrubbed(bytes(out).decode("utf-8", errors="surrogatepass"), tuple(hit.finding for hit in hits))


def scrub_held(text: str, held: Held) -> str:
    """`text` with each exact value in `held` (and its encoded forms) replaced by `MARKER`; no betterleaks scan."""
    if not held:
        return text
    data = _encode(text)
    out, cursor = bytearray(), 0
    for start, end in _merged(_held_hits(data, held)):
        out += data[cursor:start] + MARKER.encode()
        cursor = end
    out += data[cursor:]
    return bytes(out).decode("utf-8", errors="surrogatepass")


def scrub_held_head(text: str, held: Held) -> tuple[str, str]:
    """
    Split `text`, which more text will follow, into its head scrubbed as `scrub_held` would and its raw tail.

    The tail is the shortest end that could still run into a held secret (each encoded form) once more text comes: the
    longest end that begins one, or the whole secret it ends in. Write the head, keep the tail in front of what follows:
    a secret written over several pieces is whole when scrubbed. The last piece goes through `scrub_held` whole.
    """
    if not held:
        return text, ""
    data = _encode(text)
    forms = {form.encode() for value in held.values() for form in _forms(value)}
    if not forms:
        return text, ""
    cut = len(data)
    for start in range(max(0, len(data) - max(map(len, forms)) + 1), len(data)):
        if any(form.startswith(data[start:]) for form in forms):
            cut = start
            break
    for start, end in _merged(_held_hits(data, held)):
        if start < cut < end:  # a whole secret the cut runs through: kept whole in the tail
            cut = start
            break
    head, tail = (
        data[:cut].decode("utf-8", errors="surrogatepass"),
        data[cut:].decode("utf-8", errors="surrogatepass"),
    )
    return scrub_held(head, held), tail


def _encode(text: str) -> bytes:
    return text.encode("utf-8", errors="surrogatepass")


def _hits(data: bytes, held: Held) -> list[_Hit]:
    return _betterleaks_hits(data) + _held_hits(data, held)


def _merged(hits: list[_Hit]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for hit in sorted(hits, key=lambda h: (h.start, h.end)):
        if spans and hit.start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], hit.end))
        else:
            spans.append((hit.start, hit.end))
    return spans


# --- betterleaks


@functools.cache
def _binary_in(data_dir: Path) -> Path:
    return betterleaks.binary(betterleaks.host_platform(), data_dir)


def _binary() -> Path:
    return _binary_in(get_settings().data_dir)


def binary() -> Path:
    """Return this host's pinned betterleaks, the one every scan runs (and the push check on a `local` runner)."""
    return _binary()


def _run_betterleaks(data: bytes) -> list[dict[str, Any]]:
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(_ENV_CONFIG)}
    try:
        binary = _binary()
        # an empty folder as the working directory and the ignore path: no ignore file or config is ever found
        with tempfile.TemporaryDirectory(prefix="fact-scan-") as empty:
            command = [
                str(binary), "stdin", "--config", str(CONFIG), "--ignore-gitleaks-allow",
                "--gitleaks-ignore-path", empty, "--report-format", "json", "--report-path", "-",
                "--exit-code", "0", "--no-banner", "--no-color", "--log-level", "error",
            ]  # fmt: skip
            done = subprocess.run(  # noqa: S603 (the pinned binary, an argument list)
                command, input=data, capture_output=True, cwd=empty, env=env, timeout=SCAN_TIMEOUT_S, check=False
            )
    except (OSError, subprocess.SubprocessError, betterleaks.BetterleaksError) as exc:
        msg = f"betterleaks could not scan: {exc}"
        raise SecretsError(msg) from exc
    if done.returncode != 0:
        msg = f"betterleaks exited {done.returncode}: {done.stderr.decode(errors='replace')[-500:]}"
        raise SecretsError(msg)
    try:
        report = json.loads(done.stdout or b"[]")
    except ValueError as exc:
        msg = "betterleaks wrote no JSON report"
        raise SecretsError(msg) from exc
    return report or []


def _betterleaks_hits(data: bytes) -> list[_Hit]:
    starts = [0] + [m.end() for m in re.finditer(b"\n", data)]
    try:
        return [hit for found in _run_betterleaks(data) for hit in _finding_hits(data, starts, found)]
    except (KeyError, TypeError, ValueError) as exc:
        msg = f"betterleaks wrote a finding fact cannot read: {exc!r}"
        raise SecretsError(msg) from exc


def _finding_hits(data: bytes, starts: list[int], found: dict[str, Any]) -> list[_Hit]:
    """Where one betterleaks finding is: its secret within the rule's match, or the encoded fragment it came from."""
    first, last = int(found["StartLine"]), int(found["EndLine"])
    # columns are 1-based bytes, the end included
    start = starts[min(first, len(starts)) - 1] + int(found["StartColumn"]) - 1
    end = min(starts[min(last, len(starts)) - 1] + int(found["EndColumn"]), len(data))
    finding = Finding(line=first, rule=str(found["RuleID"]))
    if any(str(tag).startswith("decoded:") for tag in found.get("Tags") or []):
        return [_Hit(start, end, finding)]
    secret = str(found["Secret"]).encode("utf-8", errors="surrogatepass")
    at = data.find(secret, start, end) if secret else -1
    if at >= 0:
        return [_Hit(at, at + len(secret), finding)]
    # where betterleaks' columns do not hold it: each place the secret is written, else the whole match
    places = [m.start() for m in re.finditer(re.escape(secret), data)] if secret else []
    return [_Hit(p, p + len(secret), finding) for p in places] or [_Hit(start, end, finding)]


# --- the exact values held


def _forms(value: str) -> set[str]:
    """Return the value, its lines when it has several (a PEM), and its base64, percent-encoded and JSON-escaped forms."""
    forms = {value}
    if "\n" in value:
        forms.update(line.strip() for line in value.splitlines() if not line.strip().startswith("-----"))
    raw = value.encode()
    encoded = {base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode()}
    forms |= encoded | {form.rstrip("=") for form in encoded}  # padded when it ends a text, else not
    forms |= {
        quote(value, safe=""),
        json.dumps(value)[1:-1],
    }
    return {form for form in forms if len(form) >= MIN_SECRET_LENGTH}


def find_held(text: str, held: Held) -> list[Finding]:
    """Find the held secrets in `text` alone, no betterleaks: what a push's added lines and messages are checked for."""
    return [hit.finding for hit in _held_hits(_encode(text), held)]


def _held_hits(data: bytes, held: Held) -> list[_Hit]:
    names: dict[bytes, str] = {}
    for name, value in held.items():
        for form in _forms(value):
            names.setdefault(form.encode(), name)
    if not names:
        return []
    pattern = re.compile(b"|".join(re.escape(form) for form in sorted(names, key=lambda f: (-len(f), f))))
    return [
        _Hit(m.start(), m.end(), Finding(line=data.count(b"\n", 0, m.start()) + 1, held=names[m.group()]))
        for m in pattern.finditer(data)
    ]


# --- what a process holds


def _url_password(url: str) -> list[str]:
    try:
        password = urlsplit(url).password
    except ValueError:
        return []
    return [password, unquote(password)] if password else []


def _app_key(settings: Settings) -> str | None:
    if settings.github_app_private_key is not None:
        return settings.github_app_private_key.get_secret_value()
    if settings.github_app_private_key_path is None:
        return None
    try:
        return Path(settings.github_app_private_key_path).expanduser().read_text(encoding="utf-8")
    except OSError:
        return None  # no key to hold: nothing reads it either


def held_from_settings(settings: Settings) -> dict[str, str]:
    """
    Return every secret the settings hold, by name.

    Tokens, signing keys, the GitHub App key, database passwords, and `fact dev`'s local token. A runner adds what it
    gets for a run (its run token, the secrets its harness commands are given, the GitHub tokens) to this mapping.
    """
    named = {
        "service token": settings.service_token,
        "session secret": settings.session_secret,
        "Temporal JWT key": settings.temporal_jwt_key,
        "GitHub webhook secret": settings.github_webhook_secret,
        "S3 secret access key": settings.artifact_store.s3.secret_access_key if settings.artifact_store.s3 else None,
    }
    held = {name: secret.get_secret_value() for name, secret in named.items() if secret is not None}
    for entry in settings.runner.pools:  # each pool token the runner joins with
        if (token := entry.pool_token()) is not None:
            held[f"pool token of {entry.pool}"] = token.get_secret_value()
    held["GitHub App key"] = _app_key(settings) or ""
    held["local token"] = read_local_token(settings) or ""
    if settings.database_url is not None:
        for i, password in enumerate(_url_password(settings.database_url.get_secret_value())):
            held["database password" + (" (decoded)" if i else "")] = password
    return {name: value for name, value in held.items() if value}


_process_held: tuple[Settings, dict[str, str]] | None = None


def process_held(settings: Settings | None = None) -> dict[str, str]:
    """Return what this process holds (`held_from_settings`), read once per settings object."""
    global _process_held  # noqa: PLW0603 - one cache per process
    s = settings or get_settings()
    if _process_held is None or _process_held[0] is not s:
        _process_held = (s, held_from_settings(s))
    return dict(_process_held[1])
