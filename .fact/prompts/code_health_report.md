This is an unattended report task. Investigate, report and file what you found; change no code and write nothing to the spec.

## What you are looking for

What got clearly worse in fact's own code over the last month. [tare](https://github.com/Kahncode/tare) measures the repository every night and commits one JSON record per day to the orphan branch `tare-data`. You compare two of those records, confirm in the code what they point at, and file only what is worse and worth fixing. Most months should file little, and a month where nothing got clearly worse files nothing.

## Read the records

Read them with git, in fact's clone, from `origin/tare-data`; check nothing out. If git cannot read the branch, answer `blocked` with the error.

```bash
git ls-tree --name-only origin/tare-data   # one <YYYY-MM-DD>.json per day
git show origin/tare-data:<date>.json      # one record: always pipe it into a script, never print it
```

A record is hundreds of KB, mostly import graphs: never print a whole one, nor `imports` and `type_only_imports` in it. Take the fields you need with a short script.

1. **The newest record** is the last date. More than 3 days before today, it is a finding: the nightly job (`.github/workflows/tare.yaml`) stopped. File a task for it, which counts towards the five, and still compare.
2. **The older record** is the one whose date is closest to one month before the newest. When the two are less than three weeks apart, say so and judge the changes with that in mind.

This prints every measure to compare at both dates. Run it from fact's clone with the two dates filled in, and write your own like it for the names and the files:

```bash
uv run --no-project python -I - <older date> <newest date> <<'EOF'
import json, subprocess, sys

MEASURES = """
commit/sha
lines/by_category/app/code
lines/by_category/test/code
lines/by_language/Python/categories/app/code
lines/by_language/TypeScript/categories/app/code
lines/file_size
functions/by_category/app
functions/by_category/test
functions/by_language/Python
functions/by_language/TypeScript
functions/by_language/JavaScript
duplication/percentage
duplication/duplicated_lines
duplication/by_format/python
duplication/by_format/typescript
duplication/by_format/tsx
duplication/by_format/javascript
plugins/python/import_graph/packages/*/modules
plugins/python/import_graph/packages/*/runtime_cycles
plugins/python/import_graph/packages/*/runtime_cycle_breakers
plugins/python/cognitive_complexity
plugins/python/complexity_cap
plugins/python/type_looseness
plugins/python/suppressions
plugins/python/dependencies/projects/*/missing
plugins/python/dependencies/projects/*/transitive
plugins/python/dead_code/items
plugins/python/dead_code/lines
plugins/typescript/projects/*/files
plugins/typescript/projects/*/packages
plugins/typescript/projects/*/import_graph/modules
plugins/typescript/projects/*/import_graph/runtime_cycles
plugins/typescript/projects/*/import_graph/runtime_cycle_breakers
plugins/typescript/projects/*/cognitive_complexity
plugins/typescript/projects/*/complexity_cap
plugins/typescript/projects/*/type_looseness/type_coverage
plugins/typescript/projects/*/type_looseness/as_casts
plugins/typescript/projects/*/type_looseness/non_null_assertions
plugins/typescript/projects/*/suppressions
plugins/typescript/projects/*/dead_code/unlisted
plugins/typescript/projects/*/dead_code/files
plugins/typescript/projects/*/dead_code/exports
plugins/typescript/projects/*/dead_code/types
plugins/typescript/projects/*/dead_code/enum_members
""".split()

def load(date):
    shown = subprocess.run(["git", "show", f"origin/tare-data:{date}.json"], capture_output=True, check=True)
    return json.loads(shown.stdout)

def short(value):
    if isinstance(value, list):
        return f"{len(value)} listed"
    if isinstance(value, dict):  # the lists of the worst entries are read apart
        return json.dumps({name: item for name, item in value.items() if name != "most_complex"})
    return json.dumps(value)

def find(node, parts, path=""):
    if isinstance(node, dict) and "error" in node:
        yield path, "GAP: " + " ".join(str(node["error"]).split())[:120]
    elif node is None:
        yield path, "GAP: not in the record"
    elif not parts:
        yield path, short(node)
    elif parts[0] == "*":
        for name in node:
            yield from find(node[name], parts[1:], f"{path}/{name}")
    else:
        yield from find(node.get(parts[0]), parts[1:], f"{path}/{parts[0]}")

def at(found, path):
    return next((shown for held, shown in found.items() if f"{path}/".startswith(f"{held}/")), "GAP: not in the record")

old, new = load(sys.argv[1]), load(sys.argv[2])
for tool in sorted(old["tools"].keys() | new["tools"].keys()):
    versions = [record["tools"].get(tool, "missing") for record in (old, new)]
    if versions[0] != versions[1] or "missing" in versions:
        print(f"tool {tool}: {versions[0]} -> {versions[1]}")
print(f"tare: {old['tare']} -> {new['tare']}")
seen = set()
for measure in MEASURES:
    before, after = (dict(find(record, measure.split("/"))) for record in (old, new))
    paths = before.keys() | after.keys()
    for path in sorted(paths - seen):
        if not any(other.startswith(f"{path}/") for other in paths):  # else one date's gap covers what the other holds
            print(f"{path}\n  old {at(before, path)}\n  new {at(after, path)}")
    seen |= paths
EOF
```

A path that ends early is a gap in everything below it.

## Compare only what both records measured

- **A gap is never a zero and never an improvement.** A gap is a field the record does not hold, a `null`, an `{"error": ...}` or a `{"skipped": ...}`. Leave the measure out of the comparison, give the figure of the date that has one, and say the other is a gap.
- **What the newest record could not measure is reported** in the summary, with the tool and the start of its error: a tool `missing` in `tools`, an `error`, or a web project whose `packages` have the `status` `failed`. A field this task names that the newest record lacks altogether is reported too.
- **A tool whose version changed** between the two records (`tools`) may count differently. Compare its measures with care, only trust a change you see in the code itself, and name the tool and both versions in the summary. tare follows its own `main`, so what it counts can change with its version (`tare`) and every tool unchanged: when a figure jumps, look at the days between the two records, and distrust a jump on one day that the code of that day does not explain.

## What to compare

Python is under `plugins/python`, web code under `plugins/typescript/projects/<web or site>`. `functions`, `lines` and `duplication` cover both.

| Measure | Fields | What is behind it |
| --- | --- | --- |
| Import loops at runtime | `runtime_cycles` and `runtime_cycle_breakers` of each Python package (`import_graph/packages/<name>`) and web project (`import_graph`). Not `cycles` and `cycle_breakers`, which count type-only imports | The loops name their modules (files from the project's folder for web code); the breakers are the imports that close them. Python's loops are between the children of a package, not files |
| Long functions | `functions/by_category/<app or test>/length`: `p95`, `max` and the `distribution` over 50 lines (`51-100`, `>100`), the limit in `AGENTS.md`; the same per language in `functions/by_language` | `functions/longest` |
| Cyclomatic complexity | `functions/by_category/<app or test>/cyclomatic`; `over_cap` in `complexity_cap` | `functions/most_complex` |
| Cognitive complexity | `cognitive_complexity`: `p95`, `max`, `over_limit` | `cognitive_complexity/most_complex` |
| Duplication | `duplication`: `percentage`, `duplicated_lines`, and `by_format` for `python`, `typescript`, `tsx` and `javascript` | `duplication/largest_blocks` (`first` and `second`, each a file and its lines) |
| Type looseness | Python's `type_looseness`: `annotated_share`, `any`, `casts`. Web code's: `type_coverage` (`any`, `share`), `as_casts`, `non_null_assertions` | No list: search the code |
| Suppressions | Python: `noqa`, `type_ignore`. Web code: `eslint_disable`, `ts_ignore`, `ts_expect_error`, `ts_nocheck` | No list: search the code, for `ty: ignore` too, which tare does not count |
| Undeclared dependencies | Python: `missing` and `transitive` of each project in `dependencies/projects`. Web code: `dead_code/unlisted` | The names themselves: compare the names, not only how many |
| File size | `lines/file_size`: `avg`, `p95`, `max` and the `distribution`. It counts data files too, so `max` is often one of them | No list: count the lines of the tracked files |
| Dead code, for its trend only | Python's `dead_code`: `items`, `lines`. Web code's: `files`, `exports`, `types`, `enum_members` | None needed |

`longest` and each `most_complex` hold an `app` and a `test` list of at most 20 entries, each with its `file`, `line`, `name` and `value`. Compare both records' lists to see what is new or grew; an entry missing from the older list may only have been past its 20th place.

## Judge what is worse

- **Weigh size against growth.** Put counts over the code they were counted in (`functions` for functions, the `code` lines of the same language and category, `modules` for loops). Twice the code with twice the long functions is not worse; a share that rises is, and so is one function that grew far past the others.
- **App code comes before tests.** Something worse only in the tests is filed only when it is much worse and there is room.
- **A number alone is not a finding.** Open each file the records name and confirm the problem in the code: the loop's imports, the long function, both sides of the duplicate, the undeclared import. Read it at the older date too (`git show <the older record's commit/sha>:<path>`), so you know that it got worse in the month and was not always so. Drop what you cannot confirm.
- **Drop what is there on purpose**: what a comment, `docs/adr/` or the area's page in `docs/` explains, generated code, a table or a list of cases that is long but simple. deptry reads packages from tare's environment, not fact's: check an undeclared module against the `pyproject.toml` that should declare it, under the package's own name (`jwt` is `pyjwt`), and drop the false ones.
- **Dead code is not yours.** `architecture_deletions_report` files it. Give its trend in the summary and file nothing for it.

You cannot read the tracker, so a finding may already be filed; a person merges the duplicates.

## The report (your `summary`)

1. The two records compared (date and commit), then one short table: each measure, its figure at the older date, at the newest, and better, worse, the same or not comparable. Python and web code apart. A gap says `gap`, never `0`.
2. Below it, the gaps of the newest record, the tools whose version changed and, when it applies, that the newest record is stale.
3. What was filed, one line each.
4. What was dropped and why, one line each. When nothing got clearly worse, say so here.

## Then file the findings (`create`)

File at most five tasks, the ones worth a run each. Nothing clearly worse: answer `[]`.

- **One task per area of the code, not per metric**: a module that gained long functions, a loop and a duplicate is one task. Keep each to one PR.
- Say in plain words, first in the body, what got worse and what it costs whoever works there next.
- Then the files with their lines, the figures of both dates with the dates, and what to change. The acceptance criteria are about that code (the loop is gone, the function is split), never about a total of the repository.
- Set the `priority` to `low`, or `medium` when it already causes bugs or the nightly job stopped.
- When it needs a decision, begin the body with `Needs a decision:` and say what.
