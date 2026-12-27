"""The YAML source of the factory settings (`fact.yaml` and its overlay), each `${NAME}` in it expanded."""

import os
import re
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from pydantic_settings import YamlConfigSettingsSource

_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")


def expand_env_vars(obj: Any) -> Any:  # noqa: ANN401
    """
    Replace `${NAME}` in every string of a loaded YAML tree.

    The value comes from the environment variable NAME, else from the contents of the file at path NAME
    (a mounted secret). An unresolvable reference is left as written.
    """
    if isinstance(obj, dict):
        return {k: expand_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [expand_env_vars(v) for v in obj]
    if isinstance(obj, str):

        def replace(m: re.Match[str]) -> str:
            name = m.group(1)
            if value := os.environ.get(name):
                return value
            path = Path(name)
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
            return m.group(0)

        return _VAR_PATTERN.sub(replace, obj)
    return obj


class _ExpandingYamlSource(YamlConfigSettingsSource):
    def _read_file(self, file_path: Path | Traversable) -> dict[str, Any]:
        return expand_env_vars(super()._read_file(file_path))
