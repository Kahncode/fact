"""Languages by file extension and by manifest, and each language's test conventions."""

from __future__ import annotations

import fnmatch
from pathlib import PurePosixPath

EXTENSIONS = {
    ".py": "Python",
    ".pyi": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".astro": "Astro",
    ".rs": "Rust",
    ".cs": "C#",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".hh": "C++",
    ".hxx": "C++",
    ".c": "C",
    ".h": "C",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".swift": "Swift",
    ".rb": "Ruby",
    ".php": "PHP",
    ".scala": "Scala",
    ".lua": "Lua",
    ".sh": "Shell",
    ".bash": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".css": "CSS",
    ".scss": "CSS",
    ".html": "HTML",
    ".md": "Markdown",
    ".mdx": "Markdown",
    ".markdown": "Markdown",
}
DOC_LANGUAGES = {"Markdown"}

# A manifest names a module (its folder) and the languages it builds.
MANIFESTS = {
    "pyproject.toml": ("Python",),
    "package.json": ("JavaScript",),
    "Cargo.toml": ("Rust",),
    "CMakeLists.txt": ("C++", "C"),
    "*.csproj": ("C#",),
}
# Manifests that tell a language without making a module.
LANGUAGE_HINTS = {"setup.py": ("Python",), "tsconfig.json": ("TypeScript",), "go.mod": ("Go",)}

# Folders that hold tests in every language's convention, and the file names that are tests anywhere.
TEST_DIRS = {"test", "tests", "__tests__", "spec", "e2e"}
TEST_FILES = {
    "Python": ("test_*.py", "*_test.py", "conftest.py"),
    "TypeScript": ("*.test.*", "*.spec.*"),
    "JavaScript": ("*.test.*", "*.spec.*"),
    "Vue": ("*.test.*", "*.spec.*"),
    "Svelte": ("*.test.*", "*.spec.*"),
    "Go": ("*_test.go",),
    "Rust": (),
    "C#": ("*Tests.cs", "*Test.cs"),
    "C++": ("test_*", "*_test.*", "*_tests.*"),
    "C": ("test_*", "*_test.*"),
    "Java": ("*Test.java", "*Tests.java"),
    "Kotlin": ("*Test.kt", "*Tests.kt"),
    "Ruby": ("*_spec.rb", "*_test.rb"),
    "PHP": ("*Test.php",),
}
# .NET test projects (`Foo.Tests/`, `Foo.UnitTests/`) are folders of tests too.
TEST_DIR_PATTERNS = ("*.Tests", "*.Test", "*.UnitTests", "*.IntegrationTests")


def language_of(path: str) -> str | None:
    return EXTENSIONS.get(PurePosixPath(path).suffix.lower())


def manifest_languages(path: str) -> tuple[str, ...] | None:
    """The languages a module manifest builds, or None when the file is no module manifest."""
    name = PurePosixPath(path).name
    for pattern, languages in MANIFESTS.items():
        if fnmatch.fnmatchcase(name, pattern):
            return languages
    return None


def hinted_languages(path: str) -> tuple[str, ...]:
    return manifest_languages(path) or LANGUAGE_HINTS.get(PurePosixPath(path).name, ())


def test_folder(path: str) -> str | None:
    """The folder that makes `path` a test by convention (`web/e2e`), or None."""
    parts = PurePosixPath(path).parts[:-1]
    for index, part in enumerate(parts):
        if part.lower() in TEST_DIRS or any(fnmatch.fnmatchcase(part, pattern) for pattern in TEST_DIR_PATTERNS):
            return "/".join(parts[: index + 1])
    return None


def test_file_pattern(path: str) -> str | None:
    """The file-name convention that makes `path` a test (`*.test.*`), or None."""
    language = language_of(path)
    name = PurePosixPath(path).name
    return next((pattern for pattern in TEST_FILES.get(language or "", ()) if fnmatch.fnmatchcase(name, pattern)), None)
