"""
What a project's workflow code declares for its `ChangeSet` steps, read from the source for the Settings page.

How a change set merges and how it is classified are arguments of the workflow's `ChangeSet` step
(`merge_method`, `auto_merge`, `classify`; `docs/spec/06-workflow-authoring.md`). The API never imports a project's
code, so this reads each `.fact/workflows/*.py` file's syntax tree: a class decorated `@workflow("<name>")` and each of
its class attributes assigned a `ChangeSet(...)` call. An argument left out is the step's default; one whose value is
not a literal (nor a module-level name bound to one, nor `ClassifyRules(...)` of literals) is None, set by code this
cannot read.
"""

import ast
from collections.abc import Mapping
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


def _typed[T](value: Any, kind: type[T]) -> T | None:  # noqa: ANN401 - any literal
    return value if isinstance(value, kind) else None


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


def change_set_settings(source: str) -> dict[str, list[ChangeSetSettings]]:
    """
    Return each workflow's `ChangeSet` steps declared in one workflow file's source, by workflow name.

    A file that does not parse declares nothing here (`fact.sdk.check` reports it).
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    constants = _constants(tree)
    found: dict[str, list[ChangeSetSettings]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or (name := _workflow_name(node)) is None:
            continue
        steps = found.setdefault(name, [])
        for item in node.body:
            if not isinstance(item, ast.Assign | ast.AnnAssign) or item.value is None:
                continue
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            call = item.value
            named = len(targets) == 1 and isinstance(targets[0], ast.Name)
            if named and isinstance(call, ast.Call) and _name(call.func) == CHANGE_SET:
                steps.append(_change_set(targets[0].id, call, constants))
    return found


def workflow_change_sets(sources: Mapping[str, str]) -> dict[str, list[ChangeSetSettings]]:
    """Return the `ChangeSet` steps of every workflow the files' sources (by file name) declare, by workflow name."""
    found: dict[str, list[ChangeSetSettings]] = {}
    for _, source in sorted(sources.items()):
        for name, steps in change_set_settings(source).items():
            found.setdefault(name, steps)
    return found
