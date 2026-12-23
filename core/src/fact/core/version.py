"""
fact's one version, and the ranges projects declare against it.

fact and its SDK share one semver version, set in the root `pyproject.toml` (every workspace package takes it from
there). Before 1.0 a breaking change moves the minor version and a compatible one the patch
(`docs/spec/workflow-versions.md`, Versions). A project declares the versions it works with in its
`.fact/project.yaml` (`fact: ">=0.1"`, a minimum alone before 1.0); `in_range` says whether this fact is one of them.

Ranges follow npm's syntax, without pre-releases: comparators separated by spaces must all hold, and alternatives are
separated by `||`. A comparator is `~1.2` (`>=1.2.0 <1.3.0`), `^0.2` (`>=0.2.0 <0.3.0`), `>=`, `>`, `<=`, `<`, `=`
followed by a version, or a bare version: `0.1` means any `0.1.x`, `0.1.3` only itself.
"""

import importlib.metadata
import re
from dataclasses import dataclass
from typing import Literal, NamedTuple

VERSION = importlib.metadata.version("fact-core")  # the root pyproject.toml's, as every workspace package's

type Bump = Literal["major", "minor", "patch"]

_PARTIAL = re.compile(r"^v?(\d+)(?:\.(\d+)(?:\.(\d+))?)?$")
_COMPARATOR = re.compile(r"^(~|\^|>=|<=|>|<|=)?\s*(\S+)$")


class Version(NamedTuple):
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        """Return `X.Y.Z`."""
        return f"{self.major}.{self.minor}.{self.patch}"


def parse_version(text: str) -> Version:
    """Parse a full `X.Y.Z` version; raise `ValueError` otherwise."""
    match = _PARTIAL.match(text.strip())
    if match is None or match.group(3) is None:
        msg = f"invalid version {text!r}: expected X.Y.Z"
        raise ValueError(msg)
    return Version(*(int(part) for part in match.groups()))


@dataclass(frozen=True)
class _Bounds:
    """`low <= version < high`; None is unbounded."""

    low: Version | None = None
    high: Version | None = None

    def contains(self, version: Version) -> bool:
        return (self.low is None or version >= self.low) and (self.high is None or version < self.high)


def _partial(text: str, spec: str) -> tuple[int, int | None, int | None]:
    match = _PARTIAL.match(text)
    if match is None:
        msg = f"invalid fact range {spec!r}: {text!r} is not a version"
        raise ValueError(msg)
    major, minor, patch = match.groups()
    return int(major), None if minor is None else int(minor), None if patch is None else int(patch)


def _next(major: int, minor: int | None, patch: int | None) -> Version:
    """Return the first version past every one `major[.minor[.patch]]` matches."""
    if minor is None:
        return Version(major + 1, 0, 0)
    if patch is None:
        return Version(major, minor + 1, 0)
    return Version(major, minor, patch + 1)


def _caret_high(major: int, minor: int | None, patch: int | None) -> Version:
    """`^`: changes that do not move the leftmost non-zero part (`^0.2` stops at 0.3.0, `^1.2` at 2.0.0)."""
    if major > 0 or minor is None:
        return Version(major + 1, 0, 0)
    if minor > 0 or patch is None:
        return Version(0, minor + 1, 0)
    return Version(0, 0, patch + 1)


def _comparator(text: str, spec: str) -> _Bounds:
    match = _COMPARATOR.match(text)
    if match is None:
        msg = f"invalid fact range {spec!r}"
        raise ValueError(msg)
    operator, version = match.group(1) or "=", match.group(2)
    major, minor, patch = _partial(version, spec)
    low = Version(major, minor or 0, patch or 0)
    bounds = {
        "~": _Bounds(low, _next(major, minor, None)),
        "^": _Bounds(low, _caret_high(major, minor, patch)),
        "=": _Bounds(low, _next(major, minor, patch)),
        ">=": _Bounds(low=low),
        ">": _Bounds(low=_next(major, minor, patch)),
        "<": _Bounds(high=low),
        "<=": _Bounds(high=_next(major, minor, patch)),
    }
    return bounds[operator]


def _alternative(text: str, spec: str) -> list[_Bounds]:
    # `>= 0.1` is one comparator: join an operator standing alone to the version after it
    tokens = re.sub(r"(~|\^|>=|<=|>|<|=)\s+", r"\1", text).split()
    if not tokens:
        msg = f"invalid fact range {spec!r}: empty"
        raise ValueError(msg)
    return [_comparator(token, spec) for token in tokens]


def parse_range(spec: str) -> list[list[_Bounds]]:
    """Parse a range into its alternatives (`||`), each a list of bounds that must all hold; raise `ValueError`."""
    return [_alternative(part, spec) for part in spec.split("||")]


def in_range(spec: str, version: str = VERSION) -> bool:
    """Whether `version` (this fact's, by default) is one of the versions `spec` names."""
    parsed = parse_version(version)
    return any(all(bounds.contains(parsed) for bounds in alternative) for alternative in parse_range(spec))


def range_above(spec: str, version: str = VERSION) -> bool:
    """Whether `spec` excludes `version` only by allowing newer versions: each alternative's lower bound is past it."""
    parsed = parse_version(version)
    return all(any(b.low is not None and parsed < b.low for b in alt) for alt in parse_range(spec))


def bump(old: str, new: str) -> Bump | None:
    """How far `new` moved from `old`: the leftmost part that went up; None when it did not move forward."""
    before, after = parse_version(old), parse_version(new)
    if after <= before:
        return None
    if after.major != before.major:
        return "major"
    return "minor" if after.minor != before.minor else "patch"


def breaking_bump(version: str) -> Bump:
    """Return the bump a breaking change needs from `version`: the minor before 1.0, the major from 1.0."""
    return "minor" if parse_version(version).major == 0 else "major"
