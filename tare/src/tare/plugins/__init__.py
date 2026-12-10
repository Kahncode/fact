"""
Language plugins: the metrics only one language's tools can take, beside the core collectors every language gets.

A plugin is an object with a `language` (as `tare.languages` names it), a `name` (its key in the snapshot's
`plugins`), `versions()` (its tools' versions) and `collect(layout)`. tare runs each plugin whose language the layout
has files of. To add one (C#, Rust, C++), write a module beside `python.py` and add it to `PLUGINS`.
"""

from __future__ import annotations

from typing import Any, Protocol

from tare.detect import Layout
from tare.plugins.python import PythonPlugin


class LanguagePlugin(Protocol):
    language: str
    name: str

    def versions(self) -> dict[str, str]: ...

    def collect(self, layout: Layout) -> dict[str, Any]: ...


PLUGINS: tuple[LanguagePlugin, ...] = (PythonPlugin(),)


def active(layout: Layout) -> list[LanguagePlugin]:
    """The plugins of the languages the layout has files of."""
    return [plugin for plugin in PLUGINS if layout.languages.get(plugin.language, {}).get("files")]
