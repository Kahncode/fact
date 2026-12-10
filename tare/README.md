# tare

tare measures a codebase over time: how it grows, the signals of sloppy code, and its structure. It needs no
configuration: it detects languages, modules, tests, generated files and docs itself, and records one JSON file per
UTC day. It works on any git repository; fact is its first user.

It lives in `tare/` inside fact for now, fully self-contained (its own `pyproject.toml`, `uv.lock`, config and tests;
nothing of fact imports it and it imports nothing of fact), so `git filter-repo --subdirectory-filter tare` lifts it
into its own repository unchanged.

## Why these metrics

Classic static metrics mostly track size; history-based signals (churn, rework, duplication replacing reuse) predict
quality better. tare records size and complexity side by side and keeps the series, so charts show trends, not
thresholds. Several of the slop signals research found rising with AI-written code (GitClear, METR, DORA) are among
them: duplicated blocks, lint and type suppressions, comment and markdown bloat, larger commits. tare measures; it
never enforces a limit.

## Install

Python 3.12 or later, git, and two measuring programs on PATH, installed ahead (tare never downloads anything):

- [scc](https://github.com/boyter/scc/releases) (line counts; it flags generated files from their header markers with
  `--gen`, which tare adds to its own detection)
- [jscpd](https://github.com/kucherenko/jscpd) (duplication): `npm install -g jscpd`

The TypeScript and JavaScript plugin runs more of them, from Node.js 22 or later, installed globally (tare finds them
with `npm root -g`, or in the `node_modules` folder `TARE_NODE_MODULES` names). type-coverage needs TypeScript 6's
compiler API, which TypeScript 7 does not export. Without them, the plugin records each tool it could not run in the
snapshot and measures the rest.

```
npm install -g eslint eslint-plugin-sonarjs @typescript-eslint/parser typescript@6 knip type-coverage dependency-cruiser
```

```
uv tool install ./tare        # or, inside tare/: uv sync, then uv run tare ...
```

## Use

| Command | What it does |
| --- | --- |
| `tare detect [PATH]` | Print the layout tare detects (JSON): languages, modules, tests, generated files, docs, exclusions |
| `tare collect` | Measure every day not stored yet, from the first commit to today, into `./data/YYYY-MM-DD.json` |
| `tare collect --since 2026-11-01` | The same from a given day (`--until` ends earlier, `--ref` measures another branch) |
| `tare collect --force` | Measure the stored days of the range again |
| `tare build-site` | Write the dashboard of `./data` into `./site` (`--data`, `--out`, `--title`, default the repository's name) |

A day's record is the last commit of that UTC day on the branch's first-parent history (the last one before it on a
day without commits), checked out in a temporary git worktree (LFS objects stay pointers). A day whose commit is the
day before's reuses its metrics. Each day is written as soon as it is measured, so a stopped run resumes where it
stopped; a stored day is never measured again unless `--force` says so.

Each run then fills the rework windows that matured since the last one, over every stored day (so the first run, the
backfill, computes them over the whole history): a day's 14-day window once the 14th day after it is whole (before
today, and not after `--until`), its 30-day window the same way. A window is written once and never computed again
(`--force` rewrites the days it measures, and their windows are filled again).

## What a snapshot holds

- `date`, `commit` (`sha`, `date`), `tare` (its version), `tools` (every tool's version: scc, jscpd, lizard,
  complexipy, vulture, mccabe, deptry, grimp, git, node and the TypeScript plugin's packages, `missing` for one not
  installed), `schema`
- `layout`: what detection found, as `tare detect` prints it
- `lines` (scc): files, lines, code, comment, blank and bytes in total, per category (`app`, `test`, `docs`,
  `generated`), per language (with its categories) and per module, and `file_size`: the code lines per app and test
  file (average, p95, max, distribution); excluded files are left out
- `functions` (lizard): count, length and cyclomatic complexity (average, p95, max, distribution) of the app and test
  functions, also per category and per language; generated files are left out
- `duplication` (jscpd, default thresholds): duplicated lines and their share of the code, the number of duplicated
  blocks, the 20 largest, and per jscpd format; over app and test files, prose and data formats left out of the totals
- `markdown`: markdown files, lines and bytes, and each agent instruction file (`AGENTS.md`, `CLAUDE.md`, wherever
  they are) with its bytes, lines and estimated tokens (bytes / 4)
- `git`: the day's commits (merges left out), lines added and removed, net growth, files changed, the largest commit
- `plugins`: the metrics of each language plugin whose language the tree has files of
- `rework`, per matured window (`"14"`, `"30"` days): what became of the lines the day's commits added (the commits
  reachable from the day's commit, committed that day, merges left out; on a squash-merging branch, the day's merges),
  looked for with `git blame -w -M -C` at `end`, the branch's last commit of the window's last day. A line added is one
  blame attributes to its commit at that commit (code the commit only moved keeps its older author); generated, docs,
  lockfile and excluded files count none. It is **survived** when still blamed on its commit in the file it was added
  to, **moved** when blamed on it in another file (relocated unchanged, or its file renamed: refactoring, not rework),
  else **reworked** (changed or deleted; whitespace changes do not count). Each window holds `added`, `survived`,
  `moved`, `reworked`, the same per module, and per file with rework (the file each line was added to). Repository
  level: no split by author.

## The dashboard

`tare build-site` writes a static page (HTML, CSS, vanilla JS and Chart.js, loaded from jsDelivr with its integrity
hash) and `data.json`, the stored days reduced to what the charts draw. Serve the folder over HTTP to open it
(`python -m http.server -d site`; the page fetches `data.json`, which a `file://` page cannot). It is titled with the
repository's name, follows the system's light or dark theme (or the one picked), and has controls for the range (all,
90 days, 30 days), the resolution (daily, weekly: a level takes the week's last day, churn and net growth sum its days)
and a log or linear scale. Its sections:

- **Growth**: code lines of app, test and docs; the test ratio; code lines per module.
- **Slop signals**: markdown lines; comment share; agent instruction files (tokens); duplication; churn per day; net
  growth per week; suppressions.
- **Rework**: the weekly rework rate at 14 and 30 days (reworked lines, % of the lines the week added, over its days
  whose window matured), the survived, moved and reworked shares at 14 and 30 days, and over the range picked, the
  rework of each module and the 20 files with the most reworked lines.
- **Structure**: cyclomatic and cognitive complexity (avg, p95, max) next to function length; the function length and
  file size distributions; the modules count and the size of the largest, median and smallest module.
- **Dependencies**: the import edges and the cycle breakers of each Python package and TypeScript project over time,
  and the largest fan-in and fan-out of a module; then, for the last day, the module graph of the package or project
  picked (the most tangled first), drawn with Cytoscape.js (from jsDelivr, with its integrity hash): zoom with the
  wheel, pan by dragging, click a module for what it imports and what imports it; cycle breakers are the thick red
  links, and listed below it, beside every graph's counts. A Python package is drawn between its children (each
  squashed with its descendants, as import-linter draws it), a TypeScript project between its files. `data.json`
  holds the graphs of the last day alone, and every day's counts.
- **Detected layout** of any day, and the tool versions per day.

A metric a day does not hold (an older snapshot, a language without the plugin that measures it) leaves a gap. The
site depends only on the data and the title: built again from the same data, it is the same, byte for byte.

## Publish a dashboard on GitHub Pages

The composite action `Kahncode/fact/tare` runs the whole daily cycle. It checks the repository out with its full
history and its data branch (an orphan branch holding only the daily JSON files, `tare-data` unless `data-branch` says
otherwise, created on the first run), installs this tare with its locked dependencies, scc, jscpd and
dependency-cruiser (with TypeScript) at pinned versions (the TypeScript plugin's other tools are not installed, so
they are recorded as missing),
measures every day not stored yet up to yesterday (UTC; so each stored day is whole, and a rerun the same day adds no
file and deploys the same page), commits the new days to the data branch, builds the page and deploys it with GitHub
Pages' deploy action. Nothing is committed to the measured branch, so the daily run starts no CI and leaves its history
alone. The first run measures every day from the first commit, which takes a while on a long history.

To adopt it in another repository:

1. Turn GitHub Pages on, once: **Settings > Pages > Build and deployment > Source: GitHub Actions**.
2. Add one workflow file, `.github/workflows/tare.yaml`:

   ```yaml
   name: tare
   on:
     schedule:
       - cron: "17 3 * * *"   # once a day, UTC
     workflow_dispatch:
   permissions:
     contents: write          # the data branch
     pages: write
     id-token: write          # GitHub Pages' deploy
   concurrency:
     group: tare
     cancel-in-progress: false
   jobs:
     dashboard:
       runs-on: ubuntu-latest
       environment:
         name: github-pages
         url: ${{ steps.tare.outputs.page-url }}
       steps:
         - id: tare
           uses: Kahncode/fact/tare@main   # or a commit SHA, to pin tare
   ```

3. Optionally, a `tare.yaml` at the repository's root (below) to correct what detection finds.

Inputs: `data-branch` (default `tare-data`), `title` (default the repository, `owner/name`) and `token` (default the
job's `GITHUB_TOKEN`). Output: `page-url`. fact runs its own dashboard this way (`.github/workflows/tare.yaml`, which
checks out `tare/` and calls `uses: ./tare`).

## Detection

- **Languages** from file extensions and manifests (`pyproject.toml`, `setup.py`, `package.json`, `tsconfig.json`,
  `Cargo.toml`, `*.csproj`, `CMakeLists.txt`, `go.mod`).
- **Modules**: one per manifest folder (`pyproject.toml`, `package.json`, `Cargo.toml`, `*.csproj`, `CMakeLists.txt`);
  a file belongs to the deepest one holding it, else to the root module `.`.
- **Tests** by each language's conventions: folders `test`, `tests`, `__tests__`, `spec`, `e2e`, `*.Tests`; files
  `test_*.py`, `*_test.py`, `conftest.py`, `*.test.*`, `*.spec.*`, `*_test.go`, `*Test.java` and the like.
- **Generated**: `linguist-generated` in any `.gitattributes`, an `@generated`, `do not edit` or `<auto-generated`
  marker in a file's first 5 lines, lockfiles, and anything under a `migrations` folder.
- **Docs**: markdown.
- Only tracked files count (`git ls-files`).

## `tare.yaml`

Optional, at the root of the measured repository, read from the current checkout and applied to every day measured
(so the series stays comparable). It only overrides detection; patterns use `.gitignore` syntax.

```yaml
exclude: [vendor/, "**/fixtures/**"]   # left out of every count, git stats included
generated: [api/openapi.json]          # counted as generated, beside what tare detects
tests: [testing/]                      # counted as tests, beside what tare detects
modules:                               # regrouped modules: a name and the paths it takes
  frontend: [web/, site/]
```

## Language plugins

A plugin (`src/tare/plugins/`) measures what only one language's tools can, beside the core metrics every language
gets. It has its `languages`, a `name`, `versions()` and `collect(layout)`; add a module and list it in `PLUGINS`. It never fails the collection: a tool that
cannot run is recorded in its place as `{"error": ...}` (`{"skipped": ...}` where it does not apply), and the rest is
measured. The two plugins below give Python and TypeScript or JavaScript the same set of metrics, under the same
names:

| Metric | `python` | `typescript` (per project) |
| --- | --- | --- |
| `cognitive_complexity` | complexipy | eslint-plugin-sonarjs's `cognitive-complexity` |
| `dead_code` | vulture | knip: unused files, exports, types and dependencies |
| `suppressions` | `noqa`, `type: ignore` | `eslint-disable*`, `@ts-ignore`, `@ts-expect-error`, `@ts-nocheck` |
| `complexity_cap` | ruff's C901 cap (mccabe) | the repository's ESLint `complexity` limit, when it sets one |
| `type_looseness` | annotation coverage, `Any`, `cast(` | type-coverage, `as` casts, non-null `!` assertions |
| dependencies | deptry (`dependencies`) | knip (`dead_code`: `dependencies`, `unlisted`) |
| `import_graph` | grimp, per top-level package | dependency-cruiser |

`import_graph` has the same shape in both: `modules`, `edges` (imports between two of its modules, each pair once),
`fan_in` and `fan_out` (the largest number of modules importing one module, or one module imports, and the first
module by name with it), `cycle_breakers` (the imports whose removal would leave it acyclic, as grimp's
`nominate_cycle_breakers` picks them: import-linter's `drawgraph --show-cycle-breakers`; each `[importer, imported]`),
`cycles` (the groups of nodes that all reach one another, at the level the breakers are picked) and `imports` (each
importing module and the modules it imports). It needs no import-linter contract.

- **Python** (`python`): cognitive complexity (complexipy: average, p95, max, distribution, functions over 15), dead
  code (vulture at 60% confidence, over the app files: items, lines, by type), suppression comments (`noqa`,
  `type: ignore`), the functions at and over ruff's C901 cap (mccabe's complexity, the cap read from the
  repository's ruff config, else 10), type looseness (the share of functions with every parameter but `self` or `cls`
  and the return annotated, the uses of `Any` and the calls to `cast`), and per project (a `pyproject.toml` folder,
  its nested projects left to their own run) deptry's findings: the modules imported but not declared (`missing`),
  the dependencies never imported (`unused`), `transitive`, `misplaced_dev` and `standard_library`. deptry maps
  modules to packages from tare's environment, not the project's, so a package imported under another name (`pyjwt`
  as `jwt`) shows as both missing and unused.
  The `import_graph` (`packages`, keyed by dotted name) holds each top-level package: an app folder with an
  `__init__.py` whose parent has none; the folders between it and its source root (a `src` folder, a folder with a
  `pyproject.toml`, `setup.py` or `setup.cfg`, or the repository's root) are its namespace, so
  `core/src/fact/core` is `fact.core`. grimp builds each one in a process of its own, with its source root on the
  path (reading the files, never importing them), over its modules alone: imports of other packages are left out.
  Its cycle breakers are picked between the package's children, each squashed with its descendants, and each is one
  real import between two of them; its `cycles` are between children too. A package an installed module of the same
  name would shadow (one named as a standard library module) is recorded as an error.
- **TypeScript and JavaScript** (`typescript`), per project: each `package.json` folder, and each `tsconfig.json`
  folder outside any; a file belongs to the deepest one holding it. Over its TypeScript and JavaScript app and test
  files (generated ones left out):
  - `packages`: knip and type-coverage read the project's packages, so when it declares some and has no
    `node_modules`, tare installs them in the measured worktree with its lockfile's package manager (pnpm, yarn, bun,
    else npm; lifecycle scripts never run): `present`, `none`, `installed`, or `failed` with the error, the rest
    measured anyway;
  - ESLint runs with tare's own config (`src/tare/plugins/eslint_metrics.cjs`), never the repository's, and with its
    inline `eslint-disable` comments off, so the numbers are the same whatever its ESLint setup: cognitive complexity
    per function (average, p95, max, distribution, functions over 15, the files the parser could not read), the
    cyclomatic complexity of the `complexity_cap` (the cap read as text from the nearest ESLint config at or above
    the project, never run; none when it sets no `complexity` rule), and the `as` casts (`as const` is none) and
    non-null `!` assertions of `type_looseness`;
  - `dead_code` (knip, the project's own knip config if any): unused files, the counts of unused exports, types and
    enum members, the unused dependencies, the unlisted ones (imported, not declared) and unlisted binaries;
  - `suppressions`: the markers written after `//` or `/*` (a string holding one counts too);
  - `type_looseness.type_coverage` (type-coverage over the project's `tsconfig.json`, or each tsconfig a solution
    config references): identifiers, typed, `any` and the typed share; skipped without a `tsconfig.json`;
  - `import_graph` (dependency-cruiser, `depcruise` on PATH, no dependency-cruiser config of the repository): the
    imports between the project's app files (tests left out; type-only imports count, as grimp counts Python's),
    resolved through its tsconfig's `paths` (its own, or the referenced one setting `paths` or `baseUrl`); packages
    and files outside the project are left out. Its cycles and cycle breakers are between files, the breakers picked
    by grimp's same algorithm.

## Develop

```
uv sync
uv run ruff check .
uv run black --check .
uv run pytest            # the tests that run scc, jscpd or the TypeScript tools skip without them; TARE_REQUIRE_TOOLS=1 fails instead
```

fact's CI runs these in its `tare` job, only when `tare/**` changes.
