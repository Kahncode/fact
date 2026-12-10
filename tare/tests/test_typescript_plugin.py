from pathlib import Path
from typing import Any

import pytest
from repos import commit, init

from tare.detect import detect
from tare.plugins import active
from tare.plugins.typescript import TypeScriptPlugin, eslint_cap, projects

UTIL = """\
export function grade(score: number): string {
  if (score > 90) {
    return "a";
  }
  return score > 50 ? "b" : "c";
}

export const unusedExport = 1;

export function first(items: string[] | undefined): string {
  return items![0] as string;
}
"""

INDEX = """\
import { first, grade } from "./util";

const loose: any = JSON.parse("{}");
const label = { name: "x" } as const;
// eslint-disable-next-line no-console
console.log(grade(loose.score as number), first(undefined), label.name);
"""

PROJECT = {
    "app/package.json": '{"name": "app", "private": true, "dependencies": {"left-pad": "1.3.0"}}\n',
    "app/tsconfig.json": """{
  // strict, as most projects
  "compilerOptions": {"strict": true, "noEmit": true, "target": "es2022", "module": "esnext",
                      "moduleResolution": "bundler",},
  "include": ["src"],
}
""",
    "app/src/index.ts": INDEX,
    "app/src/util.ts": UTIL,
    "app/src/orphan.ts": "// @ts-ignore\nexport const orphan = 1;\n",
}

# Configs ESLint would find from the project (it looks up to the root): tare reads only the `complexity` cap.
# This one throws, and imports packages the repository does not have.
BROKEN_CONFIG = 'import nope from "eslint-plugin-nope";\nthrow new Error("broken");\n'
STRICT_CONFIG = 'export default [{ rules: { "sonarjs/cognitive-complexity": "off", complexity: ["error", 2] } }];\n'


def project(tmp_path: Path, name: str, extra: dict[str, str] | None = None) -> Path:
    root = init(tmp_path / name)
    commit(root, "2026-01-01T10:00:00", {**PROJECT, **(extra or {})})
    (root / "app" / "node_modules").mkdir()  # its packages count as installed: no download in a test
    return root


def measure(root: Path) -> dict[str, Any]:
    return TypeScriptPlugin().collect(detect(root))["projects"]["app"]


@pytest.mark.usefixtures("requires_ts_tools")
def test_typescript_metrics_whatever_the_repositorys_eslint_config(tmp_path: Path) -> None:
    bare = measure(project(tmp_path, "bare"))
    broken = measure(project(tmp_path, "broken", {"eslint.config.js": BROKEN_CONFIG}))
    strict = measure(project(tmp_path, "strict", {"eslint.config.mjs": STRICT_CONFIG}))

    assert bare["files"] == 3
    assert bare["packages"] == {"status": "present"}
    assert bare["suppressions"] == {"eslint_disable": 1, "ts_ignore": 1, "ts_expect_error": 0, "ts_nocheck": 0}
    cognitive = bare["cognitive_complexity"]
    assert (cognitive["functions"], cognitive["max"], cognitive["unparsed"]) == (2, 2, [])  # grade: if, ternary
    assert bare["dead_code"]["files"] == ["app/src/orphan.ts"]
    assert bare["dead_code"]["exports"] == 1
    assert bare["dead_code"]["dependencies"] == ["left-pad"]
    looseness = bare["type_looseness"]
    assert (looseness["as_casts"], looseness["non_null_assertions"]) == (2, 1)  # `as const` is no cast
    assert looseness["type_coverage"]["any"] >= 1
    assert looseness["type_coverage"]["share"] < 1
    assert bare["complexity_cap"] == {"cap": None, "source": None, "functions": 2}
    # tare's own config, never the repository's: only the cap it sets is read from it
    assert strict["complexity_cap"] == {
        "cap": 2,
        "source": "eslint.config.mjs",
        "functions": 2,
        "at_cap": 0,
        "over_cap": 1,
    }
    for other in (broken, strict):
        assert {key: value for key, value in other.items() if key != "complexity_cap"} == {
            key: value for key, value in bare.items() if key != "complexity_cap"
        }
    assert broken["complexity_cap"] == bare["complexity_cap"]


def test_a_tool_that_cannot_run_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = init(tmp_path / "repo")
    commit(root, "2026-01-01T10:00:00", PROJECT)
    layout = detect(root)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # no node, npm, pnpm, knip or type-coverage
    monkeypatch.delenv("TARE_NODE_MODULES", raising=False)

    found = TypeScriptPlugin().collect(layout)["projects"]["app"]

    assert [plugin.name for plugin in active(layout)] == ["typescript"]
    assert found["packages"]["status"] == "failed"
    assert "npm is not on PATH" in found["packages"]["error"]
    sections = (found["cognitive_complexity"], found["dead_code"], found["type_looseness"]["type_coverage"])
    for section in (*sections, found["import_graph"]):
        assert "error" in section
    assert found["suppressions"]["ts_ignore"] == 1  # read by tare itself
    assert TypeScriptPlugin().versions()["knip"] == "missing"


@pytest.mark.usefixtures("requires_ts_tools")
def test_the_module_graph_holds_the_app_files_imports_and_cycle_breakers(tmp_path: Path) -> None:
    root = init(tmp_path / "repo")
    files = {
        "app/package.json": '{"name": "app", "private": true}\n',
        "app/tsconfig.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["src/*"]}}, "include": ["src"]}\n',
        "app/src/a.ts": 'import { b } from "./b";\nexport const a = () => b;\n',
        "app/src/b.ts": 'import type { A } from "@/types";\nimport { a } from "./a";\nexport const b = (x: A) => a;\n',
        "app/src/types.ts": "export type A = string;\n",
        "app/src/main.ts": 'import { a } from "./a";\nimport left from "left-pad";\nexport default [a, left];\n',
        "app/src/a.test.ts": 'import { a } from "./a";\nexport const check = a;\n',  # tests are left out
    }
    commit(root, "2026-01-01T10:00:00", files)
    (root / "app" / "node_modules").mkdir()

    graph = measure(root)["import_graph"]

    assert graph["tool"] == "dependency-cruiser"
    # the alias resolves through the tsconfig's paths, the type-only import counts, the package does not
    assert graph["imports"] == {
        "src/a.ts": ["src/b.ts"],
        "src/b.ts": ["src/a.ts", "src/types.ts"],
        "src/main.ts": ["src/a.ts"],
    }
    assert (graph["modules"], graph["edges"]) == (4, 4)
    assert graph["fan_in"] == {"max": 2, "module": "src/a.ts"}
    assert graph["cycles"] == [["src/a.ts", "src/b.ts"]]
    assert len(graph["cycle_breakers"]) == 1
    assert graph["cycle_breakers"][0] in (["src/a.ts", "src/b.ts"], ["src/b.ts", "src/a.ts"])


def test_projects_are_package_folders_and_tsconfig_folders_outside_them(tmp_path: Path) -> None:
    root = init(tmp_path / "repo")
    files = {
        "web/package.json": "{}",
        "web/src/a.ts": "",
        "web/tools/tsconfig.json": "{}",  # inside a package: no project of its own
        "web/tools/b.ts": "",
        "web/packages/ui/package.json": "{}",
        "web/packages/ui/c.tsx": "",
        "scripts/tsconfig.json": "{}",
        "scripts/d.js": "",
        "loose.ts": "",  # in no project
        "web/src/schema.ts": "// @generated\n",
    }
    commit(root, "2026-01-01T10:00:00", files)

    assert projects(detect(root)) == {
        "scripts": ["scripts/d.js"],
        "web": ["web/src/a.ts", "web/tools/b.ts"],
        "web/packages/ui": ["web/packages/ui/c.tsx"],
    }


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ('export default [{ rules: { complexity: ["error", 12] } }];', 12),
        ("export default [{ rules: { complexity: ['warn', { max: 8 }] } }];", 8),
        ('export default [{ rules: { "complexity": "error" } }];', 20),  # the rule's default
        ('export default [{ rules: { complexity: "off" } }];', None),
        ('export default [{ rules: { "sonarjs/cognitive-complexity": ["error", 5] } }];', None),
    ],
)
def test_the_cap_is_the_eslint_complexity_rules_max(tmp_path: Path, config: str, expected: int | None) -> None:
    (tmp_path / "web").mkdir()
    (tmp_path / "eslint.config.js").write_text(config, encoding="utf-8")

    found = eslint_cap(tmp_path, tmp_path / "web")

    assert (found[0] if found else None) == expected
