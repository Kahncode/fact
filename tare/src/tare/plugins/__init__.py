"""
Language plugins: the metrics only one language's tools can take, beside the core collectors every language gets.

A plugin is an object with its `languages` (as `tare.languages` names them), a `name` (its key in the snapshot's
`plugins`), `versions()` (its tools' versions) and `collect(layout)`. tare runs each plugin of a language the layout
has files of. To add one (C#, Rust, C++), write a module beside `python.py` and add it to `PLUGINS`.

A plugin never fails the collection: a tool that cannot run is recorded in its metrics (`{"error": ...}`), and the
rest of them, and of the snapshot, are still measured.
"""

from __future__ import annotations

from typing import Any, Protocol

from tare.detect import Layout
from tare.plugins.python import PythonPlugin
from tare.plugins.typescript import TypeScriptPlugin


class LanguagePlugin(Protocol):
    languages: tuple[str, ...]
    name: str

    def versions(self) -> dict[str, str]: ...

    def collect(self, layout: Layout) -> dict[str, Any]: ...


PLUGINS: tuple[LanguagePlugin, ...] = (PythonPlugin(), TypeScriptPlugin())


def active(layout: Layout) -> list[LanguagePlugin]:
    """The plugins of the languages the layout has files of."""
    return [
        plugin
        for plugin in PLUGINS
        if any(layout.languages.get(language, {}).get("files") for language in plugin.languages)
    ]
