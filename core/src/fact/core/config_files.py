"""
fact's YAML config files read and validated into their pydantic model: `ConfigError` names the file, field and line.

`fact.core.project_config` reads `.fact/project.yaml` and `.fact/repo.yaml` through it; the workflow and schedule configs
too.
"""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError


class ConfigError(ValueError):
    """A config file is missing, unreadable or invalid. The message names the file and the field; `line` its line."""

    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(message)
        self.line = line  # 1-based, when the YAML error or the invalid field has a mark


def _format_errors(path: Path | str, err: ValidationError) -> str:
    lines = [f"{path}: invalid config"]
    for e in err.errors():
        field = ".".join(str(p) for p in e["loc"]) or "<root>"
        lines.append(f"  {field}: {e['msg']}")
    return "\n".join(lines)


def load_config_file[T: BaseModel](path: Path, model: type[T]) -> T:
    """Load and validate one YAML config file; `ConfigError` names the file and the field."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        msg = f"{path}: file not found"
        raise ConfigError(msg) from None
    except OSError as exc:
        msg = f"{path}: cannot read file: {exc}"
        raise ConfigError(msg) from exc
    return _parse(text, str(path), model)


def _parse[T: BaseModel](text: str, path: str, model: type[T]) -> T:
    try:
        raw: Any = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        msg = f"{path}: cannot read file: {exc}"
        mark = getattr(exc, "problem_mark", None)
        raise ConfigError(msg, mark.line + 1 if mark is not None else None) from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        msg = f"{path}: expected a mapping at the top level"
        raise ConfigError(msg)
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        lines = (_line_of(text, e["loc"]) for e in exc.errors())
        line = next((n for n in lines if n is not None), None)  # the first invalid field with a mark
        raise ConfigError(_format_errors(path, exc), line) from exc


def _line_of(text: str, loc: tuple[int | str, ...]) -> int | None:
    """Return the 1-based line of the YAML node at `loc` (its deepest part found), None when there is none."""
    try:
        node = yaml.compose(text)
    except yaml.YAMLError:
        return None
    if not loc:
        return None
    line = None
    for part in loc:
        child = _child(node, part)
        if child is None:
            break
        node, line = child, child.start_mark.line + 1
    return line


def _child(node: yaml.Node | None, part: int | str) -> yaml.Node | None:
    if isinstance(node, yaml.MappingNode):
        return next((value for key, value in node.value if key.value == part), None)
    if isinstance(node, yaml.SequenceNode) and isinstance(part, int) and 0 <= part < len(node.value):
        return node.value[part]
    return None


def parse_config[T: BaseModel](text: str, path: str, model: type[T]) -> T:
    """Parse and validate the text of one YAML config file read elsewhere (GitHub); `path` names it in errors."""
    return _parse(text, path, model)
