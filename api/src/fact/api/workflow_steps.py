"""
What a project's workflow code declares for its `ChangeSet` steps, read from the source for the Settings page.

How a change set merges and how it is classified are arguments of the workflow's `ChangeSet` step
(`merge_method`, `auto_merge`, `classify`; `docs/spec/06-workflow-authoring.md`). The API never imports a project's
code, so this reads each `.fact/workflows/*.py` file's syntax tree: a class decorated `@workflow("<name>")` and each of
its class attributes assigned a `ChangeSet(...)` call, those it inherits from a class of these files included. An argument left out is the step's default; one whose value is
not a literal (nor a module-level name bound to one, nor `ClassifyRules(...)` of literals) is None, set by code this
cannot read.
"""

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from fact.core.classification import ClassifyRules
from pydantic import BaseModel, ValidationError

CHANGE_SET = "ChangeSet"
CLASSIFY_RULES = "ClassifyRules"
WORKFLOW_DECORATOR = "workflow"
SOURCE_SUFFIX = ".py"
DEFAULT_MERGE_METHOD = "squash"  # `ChangeSet`'s defaults (`fact.sdk.change_set_step`)
DEFAULT_AUTO_MERGE = True
UNREADABLE = object()  # a value the source does not spell as a literal


class ChangeSetSettings(BaseModel):
    """One `ChangeSet` step of a workflow, as its declaration sets it; None: set by code the page cannot read."""

    step: str  # the class attribute, the step's name
    merge_method: str | None = DEFAULT_MERGE_METHOD
    auto_merge: bool | None = DEFAULT_AUTO_MERGE
    classify: ClassifyRules | None = ClassifyRules()


def _name(node: ast.expr) -> str | None:
    """Return the called or decorating name: `ChangeSet` for `ChangeSet` and `sdk.ChangeSet`."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _constants(tree: ast.Module) -> dict[str, Any]:
    """Return the module's top-level names bound once to a literal, such as `MAX_CI_FIXES = 2`."""
    found: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            target, value = node.target.id, node.value
        else:
            continue
        try:
            found[target] = ast.literal_eval(value)
        except ValueError:
            found[target] = UNREADABLE
    return found


def _literal(node: ast.expr, constants: Mapping[str, Any]) -> Any:  # noqa: ANN401 - any literal
    if isinstance(node, ast.Name):
        return constants.get(node.id, UNREADABLE)
    try:
        return ast.literal_eval(node)
    except ValueError:
        return UNREADABLE


def _classify(node: ast.expr, constants: Mapping[str, Any]) -> ClassifyRules | None:
    if not isinstance(node, ast.Call) or _name(node.func) != CLASSIFY_RULES or node.args:
        return None
    values = {k.arg: _literal(k.value, constants) for k in node.keywords if k.arg is not None}
    if len(values) != len(node.keywords) or UNREADABLE in values.values():
        return None
    try:
        return ClassifyRules.model_validate(values)
    except ValidationError:
        return None


def _typed[T](value: Any, expected: type[T]) -> T | None:  # noqa: ANN401 - any literal
    return value if isinstance(value, expected) else None


def _change_set(step: str, call: ast.Call, constants: Mapping[str, Any]) -> ChangeSetSettings:
    found = ChangeSetSettings(step=step)
    for keyword in call.keywords:
        if keyword.arg == "merge_method":
            found.merge_method = _typed(_literal(keyword.value, constants), str)
        elif keyword.arg == "auto_merge":
            found.auto_merge = _typed(_literal(keyword.value, constants), bool)
        elif keyword.arg == "classify":
            found.classify = _classify(keyword.value, constants)
        elif keyword.arg is None:  # `**options`: any of them may be in there
            found = ChangeSetSettings(step=step, merge_method=None, auto_merge=None, classify=None)
    return found


def _workflow_name(node: ast.ClassDef) -> str | None:
    """Return the name `@workflow("<name>")` gives the class; None for a class it does not decorate."""
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call) and _name(decorator.func) == WORKFLOW_DECORATOR and decorator.args:
            first = decorator.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                return first.value
    return None


@dataclass
class _Class:
    """A class of a workflow file: its bases, its own `ChangeSet` steps and attributes, the workflow it declares."""

    bases: list[str]
    steps: dict[str, ChangeSetSettings]  # the `ChangeSet(...)` it assigns in its own body
    attributes: set[str]  # every name its own body assigns, `ChangeSet` or not
    workflow: str | None  # the name `@workflow` gives it; None for a base class
    file: str


@dataclass
class WorkflowCode:
    """One workflow as its code declares it: the file holding it and its `ChangeSet` steps, inherited ones included."""

    file: str  # the file name, such as `standard` for `.fact/workflows/standard.py`
    change_sets: list[ChangeSetSettings] = field(default_factory=list)


def _classes(source: str, file: str) -> dict[str, _Class]:
    """Return the top-level classes of one file's source by class name; a file that does not parse has none."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    constants = _constants(tree)
    found: dict[str, _Class] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        bases = [b for b in map(_name, node.bases) if b is not None]
        cls = _Class(bases=bases, steps={}, attributes=set(), workflow=_workflow_name(node), file=file)
        for item in node.body:
            if not isinstance(item, ast.Assign | ast.AnnAssign) or item.value is None:
                continue
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            cls.attributes.update(names)
            call = item.value
            if len(targets) == 1 and names and isinstance(call, ast.Call) and _name(call.func) == CHANGE_SET:
                cls.steps[names[0]] = _change_set(names[0], call, constants)
        found[node.name] = cls
    return found


def _resolved(
    name: str, classes: Mapping[str, _Class], seen: frozenset[str] = frozenset()
) -> dict[str, ChangeSetSettings]:
    """
    Return the `ChangeSet` steps of the class `name`, with those it inherits from the classes these files declare.

    As Python's attribute lookup: its own body first, then its bases in order. A name its body assigns otherwise
    (`ship = make_ship()`) over an inherited step is that step set by code this cannot read.
    """
    cls = classes.get(name)
    if cls is None or name in seen:
        return {}
    steps: dict[str, ChangeSetSettings] = {}
    for base in reversed(cls.bases):
        steps.update(_resolved(base, classes, seen | {name}))
    for attribute in cls.attributes & steps.keys() - cls.steps.keys():
        steps[attribute] = ChangeSetSettings(step=attribute, merge_method=None, auto_merge=None, classify=None)
    steps.update(cls.steps)
    return steps


def change_set_settings(source: str) -> dict[str, list[ChangeSetSettings]]:
    """
    Return each workflow's `ChangeSet` steps declared in one workflow file's source, by workflow name.

    A file that does not parse declares nothing here (`fact.sdk.check` reports it).
    """
    return {name: code.change_sets for name, code in workflow_change_sets({"": source}).items()}


def workflow_change_sets(sources: Mapping[str, str]) -> dict[str, WorkflowCode]:
    """
    Return every workflow the files' sources (by file name) declare, by workflow name, with its `ChangeSet` steps.

    A step it inherits from a class of these files is its; one from a class elsewhere (the SDK, another package) is not
    seen. The first file by name declaring a workflow wins.
    """
    classes: dict[str, _Class] = {}
    for file, source in sorted(sources.items()):
        for name, cls in _classes(source, file).items():
            classes.setdefault(name, cls)
    found: dict[str, WorkflowCode] = {}
    for name, cls in classes.items():
        if cls.workflow is not None and cls.workflow not in found:
            found[cls.workflow] = WorkflowCode(file=cls.file, change_sets=list(_resolved(name, classes).values()))
    return found
