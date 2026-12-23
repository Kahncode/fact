"""
The SDK API snapshot (`sdk/api-snapshot.json`): what fact promises projects, and the version check against it.

The snapshot holds fact's version and what a project's `.fact/` depends on: every public `fact.sdk` name (`__all__`)
with its signature and, for a class, its public members' signatures (for an enum, its values); the JSON schemas of
`.fact/project.yaml` and of a schedule file, `.fact/schedules/<name>.yaml` (their prose descriptions left out); and the
step protocol of project `Script` steps (`fact.core.step_protocol`) and the harness protocol of agent sessions
(`fact.core.harness_protocol`); and the sandbox contract (`fact.core.sandbox_contract`): the build arguments a project's
Dockerfile gets and each requirement of its image.

`check` compares the committed snapshot with the live one (`fact.core.schema_diff`): a change with the version where
the snapshot left it fails, and so does a breaking change (a name, member or field removed, a signature or a type
changed, a field made required, a build argument removed, a requirement added to the image) that moved only the patch,
where before 1.0 it needs the minor; a requirement dropped is compatible. A signature that only
adds keyword-only parameters with defaults (`Agent(..., writes=True)`) is an addition: every existing call still works.
So is a numeric bound relaxed in a file schema a project writes (`project.yaml`, a schedule: `fact.sdk.schema_bounds`):
every file that loaded still loads.
Once the version moved
far enough, regenerate the snapshot: `uv run python scripts/sdk_snapshot.py`, which refuses to write it otherwise.
"""

import annotationlib
import enum
import inspect
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fact.core import harness_protocol, sandbox_contract, schema_diff, step_protocol
from fact.core.project_config import ProjectConfig
from fact.core.schedule_config import ScheduleConfig
from fact.core.version import VERSION, Bump, breaking_bump, bump
from fact.sdk.schema_bounds import relaxed

SNAPSHOT_PATH = Path(__file__).resolve().parents[3] / "api-snapshot.json"
REGENERATE_COMMAND = "uv run python scripts/sdk_snapshot.py"
VERSION_KEY = "version"
_RANK: dict[Bump, int] = {"patch": 0, "minor": 1, "major": 2}
_PROSE = frozenset({"description", "title"})
SANDBOX_KEY = "sandbox_contract"
FILE_SCHEMAS = (
    "project_yaml",
    "schedule_yaml",
)  # the files a project writes and fact reads: a bound relaxed is compatible
REQUIRES_KEY = "image_requires"  # compared the other way round: a requirement added breaks, one dropped does not

type Json = Any


class _Annotation(str):
    """An annotation's source text, shown without quotes in a signature."""

    __slots__ = ()

    def __repr__(self) -> str:
        return str(self)


def _signature(obj: Callable[..., object]) -> str:
    signature = inspect.signature(obj, annotation_format=annotationlib.Format.STRING)
    empty = inspect.Parameter.empty
    parameters = [
        p.replace(annotation=_Annotation(p.annotation)) if p.annotation is not empty else p
        for p in signature.parameters.values()
    ]
    ret = signature.return_annotation
    return str(
        signature.replace(parameters=parameters, return_annotation=_Annotation(ret) if ret is not empty else ret)
    )


def _member(owner: type, name: str, cls: type) -> str:
    raw = vars(owner)[name]
    if isinstance(raw, property):
        ret = annotationlib.get_annotations(raw.fget, format=annotationlib.Format.STRING).get("return", "")
        return f"property -> {ret}" if ret else "property"
    if isinstance(raw, (classmethod, staticmethod)):
        return f"{type(raw).__name__} {_signature(getattr(cls, name))}"
    if inspect.isfunction(raw):
        prefix = "async def" if inspect.iscoroutinefunction(raw) else "def"
        return f"{prefix} {_signature(raw)}"
    annotation = annotationlib.get_annotations(owner, format=annotationlib.Format.STRING).get(name)
    return f"attribute: {annotation}" if annotation else f"attribute: {type(raw).__name__}"


def _describe_class(cls: type) -> dict[str, Json]:
    members: dict[str, str] = {}
    for name in sorted(dir(cls)):
        if name.startswith("_"):
            continue
        owner = next(c for c in cls.__mro__ if name in vars(c))
        if owner is not object:
            members[name] = _member(owner, name, cls)
    return {"entry_type": "class", "signature": _signature(cls), "members": members}


def _describe(obj: object) -> dict[str, Json]:
    """Describe a class with its members (an enum with its values), or a function with its signature."""
    if inspect.isclass(obj) and issubclass(obj, enum.Enum):
        return {"entry_type": "enum", "values": {member.name: member.value for member in obj}}
    if inspect.isclass(obj):
        return _describe_class(obj)
    return {"entry_type": "function", "signature": _signature(obj)}  # type: ignore[arg-type]


def sdk_api() -> dict[str, Json]:
    """Every public `fact.sdk` name with its signature, and a class's public members."""
    import fact.sdk  # noqa: PLC0415 - the package whose API this is, imported when asked

    described: dict[str, Json] = {}
    for name in sorted(fact.sdk.__all__):
        described[name] = _describe(getattr(fact.sdk, name))
    return described


def _without_prose(node: Json, *, in_properties: bool = False) -> Json:
    """Drop the schema's descriptions and titles (docstrings, not contract); a field named so stays."""
    if isinstance(node, dict):
        return {
            k: _without_prose(v, in_properties=k == "properties" and not in_properties)
            for k, v in node.items()
            if in_properties or k not in _PROSE or not isinstance(v, str)
        }
    if isinstance(node, list):
        return [_without_prose(item) for item in node]
    return node


def live_snapshot(version: str = VERSION) -> dict[str, Json]:
    return {
        VERSION_KEY: version,
        "sdk": sdk_api(),
        "project_yaml": _without_prose(ProjectConfig.model_json_schema()),
        "schedule_yaml": _without_prose(ScheduleConfig.model_json_schema()),
        "step_protocol": _without_prose(step_protocol.contract()),
        "harness_protocol": _without_prose(harness_protocol.contract()),
        SANDBOX_KEY: sandbox_contract.contract(),
    }


def dump(snapshot: dict[str, Json]) -> str:
    """Render with sorted keys and LF endings, so diffs stay small and output is stable."""
    return json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_snapshot(snapshot: dict[str, Json], path: Path = SNAPSHOT_PATH) -> None:
    path.write_bytes(dump(snapshot).encode("utf-8"))


def read_snapshot(path: Path = SNAPSHOT_PATH) -> dict[str, Json]:
    return json.loads(path.read_text(encoding="utf-8"))


def _content(snapshot: dict[str, Json]) -> dict[str, Json]:
    return {k: v for k, v in snapshot.items() if k != VERSION_KEY}


def _split_requirements(content: dict[str, Json]) -> tuple[dict[str, Json], set[str]]:
    """Return `content` without the sandbox image's requirements, and those requirements."""
    sandbox = dict(content.get(SANDBOX_KEY, {}))
    requires = set(sandbox.pop(REQUIRES_KEY, []))
    return ({**content, SANDBOX_KEY: sandbox} if SANDBOX_KEY in content else content), requires


def _differences(published: dict[str, Json], live: dict[str, Json]) -> schema_diff.Differences:
    """
    Compare the snapshots' contents: a removal or change breaks, an addition does not, but for the image's requirements.

    A requirement a project's image must meet is the other way round: one added breaks every image that lacks it, one
    dropped breaks none. A snapshot without the sandbox contract gains it whole, as one addition.
    """
    old, old_requires = _split_requirements(_content(published))
    new, new_requires = _split_requirements(_content(live))
    if SANDBOX_KEY not in old:
        old_requires = new_requires
    old = {key: relaxed(value, new.get(key)) if key in FILE_SCHEMAS else value for key, value in old.items()}
    differences = schema_diff.compare(_extended(old, new), new)
    path = f"/{SANDBOX_KEY}/{REQUIRES_KEY}"
    differences.breaking += [f"added {path}: {item}" for item in sorted(new_requires - old_requires)]
    differences.added += [f"dropped {path}: {item}" for item in sorted(old_requires - new_requires)]
    return differences


def _extended(published: Json, live: Json, *, members: bool = False) -> Json:
    """
    Return `published` with each signature `live` only extends replaced by the live one, which then counts as added.

    A signature is a function's `signature`, or a class member (`members`: `def (...)`, `async def (...)`). `added`
    collects nothing here: the replaced signature compares equal, and `refusal` still needs the version moved for it,
    as the snapshots differ.
    """
    if isinstance(published, dict) and isinstance(live, dict):
        return {
            key: (
                live[key]
                if (key == "signature" or members) and _only_adds_keywords(value, live.get(key))
                else _extended(value, live.get(key), members=key == "members")
            )
            for key, value in published.items()
        }
    return published


def _only_adds_keywords(old: Json, new: Json) -> bool:
    """Whether signature `new` is `old` with keyword-only parameters, each with a default, added at its end."""
    if not isinstance(old, str) or not isinstance(new, str) or old == new or "(" not in old or "(" not in new:
        return False
    old_prefix, old = old[: old.index("(")], old[old.index("(") :]  # a method's `async def ` stays as it was
    new_prefix, new = new[: new.index("(")], new[new.index("(") :]
    if old_prefix != new_prefix:
        return False
    old_params, old_ret = _split_signature(old)
    new_params, new_ret = _split_signature(new)
    if old_ret != new_ret or new_params[: len(old_params)] != old_params:
        return False
    star = next((i for i, p in enumerate(new_params) if p.startswith("*") and not p.startswith("**")), None)
    added = new_params[len(old_params) :]
    if star is None or star >= len(old_params):  # a `*` added with them is fine; a positional parameter is not
        added = added[1:] if star == len(old_params) else []
    return bool(added) and all(" = " in p and not p.startswith("*") for p in added)


def _split_signature(signature: str) -> tuple[list[str], str]:
    """Split `(a: int, *, b: str = 'x') -> None` into its top-level parameters and its return annotation."""
    depth, params, current, end = 0, [], "", len(signature)
    for i, char in enumerate(signature[1:], start=1):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                end = i
                break
            depth -= 1
        if char == "," and depth == 0:
            params.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        params.append(current.strip())
    return params, signature[end + 1 :].strip()


def refusal(published: dict[str, Json], live: dict[str, Json]) -> list[str]:
    """
    Why the live version cannot follow the published snapshot; [] when it may (then regenerate if they differ).

    Any change needs the version moved forward; a breaking one needs `breaking_bump` (the minor before 1.0).
    """
    old, new = published[VERSION_KEY], live[VERSION_KEY]
    moved = bump(old, new)
    if new != old and moved is None:
        return [f"fact's version went back from {old} to {new}"]
    differences = _differences(published, live)
    if not differences:
        if moved is None and _content(published) != _content(live):  # only compatible extensions: still a change
            return [f"the SDK API changed but fact's version is still {old}: move the patch in the root pyproject.toml"]
        return []
    needed: Bump = breaking_bump(old) if differences.breaking else "patch"
    changes = [f"  - {item}" for item in differences.breaking + differences.added]
    if moved is None:
        head = f"the SDK API changed but fact's version is still {old}: move the {needed} in the root pyproject.toml"
        return [head, *changes]
    if _RANK[moved] < _RANK[needed]:
        head = f"a breaking SDK API change needs a {needed} bump from {old}, but {new} moves only the {moved}"
        return [head, *[f"  - {item}" for item in differences.breaking]]
    return []


def check(published: dict[str, Json], live: dict[str, Json]) -> list[str]:
    """List what is wrong with the committed snapshot against the live one; [] when it matches."""
    if problems := refusal(published, live):
        return problems
    if published != live:
        return [f"the SDK API snapshot is not at fact {live[VERSION_KEY]}: run `{REGENERATE_COMMAND}`"]
    return []
