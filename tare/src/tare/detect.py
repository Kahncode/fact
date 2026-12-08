"""Detect a tree's layout with no configuration: languages, modules, tests, generated files and docs."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from tare import generated, languages
from tare.config import Config
from tare.files import list_files
from tare.paths import collapse, spec

APP, TEST, DOCS, GENERATED = "app", "test", "docs", "generated"
CATEGORIES = (APP, TEST, DOCS, GENERATED)
ROOT_MODULE = "."


@dataclass(frozen=True)
class File:
    path: str
    language: str | None
    module: str
    category: str


@dataclass
class Layout:
    root: Path
    config: Config
    files: dict[str, File] = field(default_factory=dict)  # every file counted, the excluded ones left out
    excluded: list[str] = field(default_factory=list)
    modules: dict[str, dict[str, Any]] = field(default_factory=dict)
    languages: dict[str, dict[str, Any]] = field(default_factory=dict)
    test_folders: list[str] = field(default_factory=list)
    test_patterns: Counter[str] = field(default_factory=Counter)
    generated_reasons: Counter[str] = field(default_factory=Counter)

    def paths(self, *categories: str, language: str | None = None) -> list[str]:
        """The counted files of these categories (all when none), of one language when given."""
        return [
            item.path
            for item in self.files.values()
            if (not categories or item.category in categories) and (language is None or item.language == language)
        ]

    def as_dict(self) -> dict[str, Any]:
        every = list(self.files)
        return {
            "languages": self.languages,
            "modules": self.modules,
            "tests": {
                "files": len(self.paths(TEST)),
                "folders": self.test_folders,
                "patterns": dict(sorted(self.test_patterns.items())),
            },
            "generated": {
                "files": len(self.paths(GENERATED)),
                "reasons": dict(sorted(self.generated_reasons.items())),
                "paths": collapse(self.paths(GENERATED), every),
            },
            "docs": {"files": len(self.paths(DOCS)), "paths": collapse(self.paths(DOCS), every)},
            "excluded": {"files": len(self.excluded), "paths": collapse(self.excluded, [*every, *self.excluded])},
            "config": self.config.as_dict(),
        }


def _modules(files: list[str], config: Config) -> dict[str, dict[str, Any]]:
    modules: dict[str, dict[str, Any]] = {}
    for name, patterns in config.modules.items():
        modules[name] = {"paths": list(patterns), "manifests": [], "languages": [], "files": 0}
    for path in files:
        found = languages.manifest_languages(path)
        if found is None:
            continue
        folder = PurePosixPath(path).parent.as_posix()
        modules.setdefault(folder, {"paths": [folder], "manifests": [], "languages": [], "files": 0})
    modules.setdefault(ROOT_MODULE, {"paths": [ROOT_MODULE], "manifests": [], "languages": [], "files": 0})
    return modules


def _module_finder(modules: dict[str, dict[str, Any]], config: Config):  # noqa: ANN202
    regrouped = [(name, spec(patterns)) for name, patterns in config.modules.items()]
    named = (name for name in modules if name not in config.modules and name != ROOT_MODULE)
    folders = sorted(named, key=len, reverse=True)

    def module_of(path: str) -> str:
        for name, matcher in regrouped:
            if matcher.match_file(path):
                return name
        return next((name for name in folders if path.startswith(f"{name}/")), ROOT_MODULE)

    return module_of


def _category(layout: Layout, path: str, language: str | None, matchers: dict[str, Any]) -> str:
    reason = "config" if matchers["generated"].match_file(path) else None
    reason = reason or generated.reason(layout.root, path, matchers["attributes"])
    if reason:
        layout.generated_reasons[reason] += 1
        return GENERATED
    if language in languages.DOC_LANGUAGES:
        return DOCS
    if matchers["tests"].match_file(path):
        layout.test_patterns["config"] += 1
        return TEST
    folder = languages.test_folder(path)
    if folder:
        if folder not in layout.test_folders:
            layout.test_folders.append(folder)
        return TEST
    pattern = languages.test_file_pattern(path)
    if pattern:
        layout.test_patterns[pattern] += 1
        return TEST
    return APP


def detect(root: Path, config: Config | None = None) -> Layout:
    config = config or Config()
    every = list_files(root)
    excluded = spec(config.exclude)
    layout = Layout(root=root, config=config, excluded=[path for path in every if excluded.match_file(path)])
    files = [path for path in every if not excluded.match_file(path)]
    layout.modules = _modules(files, config)
    module_of = _module_finder(layout.modules, config)
    matchers = {
        "generated": spec(config.generated),
        "tests": spec(config.tests),
        "attributes": generated.attribute_matcher(root, files),
    }
    found: dict[str, dict[str, Any]] = {}
    for path in files:
        language = languages.language_of(path)
        item = File(path, language, module_of(path), _category(layout, path, language, matchers))
        layout.files[path] = item
        layout.modules[item.module]["files"] += 1
        if languages.manifest_languages(path) is not None:
            layout.modules[item.module]["manifests"].append(path)
        if language:
            entry = found.setdefault(language, {"files": 0, "manifests": []})
            entry["files"] += 1
            if language not in layout.modules[item.module]["languages"]:
                layout.modules[item.module]["languages"].append(language)
        for hinted in languages.hinted_languages(path):
            found.setdefault(hinted, {"files": 0, "manifests": []})["manifests"].append(path)
    layout.languages = dict(sorted(found.items(), key=lambda pair: (-pair[1]["files"], pair[0])))
    layout.test_folders.sort()
    # a manifest's folder whose files were all regrouped elsewhere (tare.yaml) is no module
    layout.modules = {name: module for name, module in layout.modules.items() if module["files"]}
    for module in layout.modules.values():
        module["languages"].sort()
    return layout
