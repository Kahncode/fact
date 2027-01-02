# Workflow versions

What identifies the code a run executes, how runs stay pinned to it, how a project's config is checked before it runs,
and what fact promises not to break.

## Versions

Three things carry a version:

- **fact and its SDK** share one semver version. Before 1.0 a breaking change moves the minor version and a compatible
  one the patch.
- **A project's config version** is the git tree hash of its `.fact/` (its base's included): workflows, prompts and
  config, nothing else. A commit outside `.fact/` keeps it.
- **A run's version** is `<fact version>+<config version>`, and the run also records the home commit it loaded from.
  Benchmarks compare versions by it.
- **A [built-in workflow](project-config.md#built-in-workflows)'s version** is fact's alone. Its runs are versioned
  apart from the project's own in the project's namespace, so a config version never moves them and a refused one never
  stops them.

A change that affects projects moves fact's version: the public `fact.sdk` API, the step protocol, the schema of
`.fact/project.yaml`, the sandbox contract (the build arguments fact gives a project's Dockerfile and what it requires
of its image), prompt variables. A committed snapshot of them makes a forgotten bump fail a test.

A project declares the versions of fact it works with in `.fact/project.yaml`, in npm's range syntax. Before 1.0 it
declares a minimum alone (`fact: ">=0.28"`): onboarding's starter, fact's own `.fact/` folders and every example write
it so. A `.fact/` change that needs something new in fact raises that minimum to the version that brought it, so an
older fact refuses the config instead of failing on it.

Why no upper bound: minor versions move too often before 1.0, and most of their breaking changes touch nothing a given
project uses. Whether a project works with a newer fact is what the check says, and [an error its code
raises](project-problems.md#workflow-code-errors) says the rest. An upper bound a project writes still refuses. A
factory-wide minimum for projects was rejected: no rule would reliably raise it.

 Before 1.0 that range and the check below are the only compatibility machinery: nothing is kept for old versions, and
 there are no git tags.

## How pinning is built

A run finishes on the version it started on. Why: [A version drains for a
day](../adr/2026-12-19-a-version-drains-for-a-day.md) and [Pinned runs with Worker Deployment
Versioning](../adr/2026-11-25-pinned-runs-worker-versioning.md).

- A run's activities run on workers of the same fact build as its workflow.
- Versions run side by side. An older one keeps its workers until its last run has ended, within the limits the hosted
  factory sets ([upgrades](upgrades.md)), and the UI lists versions with their run counts.
- A new config version loads in the running worker, beside the old one, and new runs go to it. A new fact version needs
  a new worker generation ([upgrades](upgrades.md)).
- To move a run to newer code, a person stops it and starts its task again: the new run resumes from its branches, PRs
  and handoff note ([runs](runs.md)).

A gate can stay open for weeks. Its only cost is that its run's version keeps its workers meanwhile. So the hosted
factory keeps an old version a day at most, then stops the runs still on it and starts their tasks again on the current
one.

## Noticing a config change

- With webhooks, a push to a home's or a base's branch records its new head, and workers read that record. Asking git
  stays as a fallback every few minutes.
- Without webhooks, in local development, workers ask each home and base every 30 s.

## Changing a workflow

1. Open a task on the project; fact can do the work.
2. The PR's CI checks the workflows, and the run that made the change has checked them in its workspace. fact's own CI
   also replays recorded run histories through the workflow code, so code that is not deterministic fails a test.
3. Once it merges, the new config version is made current and new runs use it.
4. Runs in flight finish on the old one.

## Checking a project's workflows

`python -m fact.sdk.check .fact` checks that:

- the workflows import, and import only what they may;
- the declared range includes this fact version;
- the stage manifest can be derived;
- every prompt and script they name exists;
- the step declarations, workflow files and hooks are valid;
- the types of its Python files are right: a field or a step option that does not exist, a missing or wrong argument.

The type check blocks like the rest, wherever the check runs. Why: the workflows import and derive their manifest with
such a mistake in them, which would show only in the middle of a run. It uses ty at the version fact pins, with fact's
own choice of rules, never the project's: only rules that name a real mistake, so a warning or a matter of style refuses
nothing. A line ty is wrong about takes `# ty: ignore[<rule>]`.

It runs in four places:

- **On the person's machine**, as `fact-check`, run with nothing but `uv` in one command, at the factory's version, from
  fact's public repository at that commit (`uvx --from "fact-sdk @ git+<repository>@<sha>#subdirectory=sdk" fact-check
  .fact`). A new project's first `.fact/` is checked this way by the person's agent ([onboarding](onboarding.md)), and
  the prompts fact gives an agent name that command.
- **In the project's CI**, through a reusable GitHub Action or the same `uvx` command, against fact's `main` until 1.0
  and a release from then on.
- **In a run whose change touches `.fact/`**, as one of its checks, against the fact version that change targets. In
  fact's own repository that is the workspace's own SDK, so one run can break the SDK and fix the workflows that use it.
- **When a worker loads a config version.**

## A refused version

A version that fails the check is refused, never fatal. Its runs do not start, its tasks are held, a notification says
why, and every other project and version keeps running.

A project whose newest version is refused keeps its current one. How a refusal is classed and shown is in [project
problems](project-problems.md).

## Workflow versions

A workflow version is the shape of a workflow type's stage graph: its stages' ids, executors and loops, labels and
descriptions aside. Versions are numbered v1, v2 and so on, per workflow type, in the order their first runs started.

Runs of one shape are one version whatever their prompts, settings, home commit or fact release, which are parameters of
it. Splitting on every commit or release would leave no history to read.

The run graph's edges ([ui-runs](ui-runs.md#run-graph)) are drawn from that shape, so they make no version of their own:
the main path is the stages' order, and every other edge is a stage's loop or a library step's own shape. One change to
a workflow's graph is one new version. The moves its runs' history adds are not part of the shape, and what the graph
leaves out (the checkpoint stage, drawn inside the step it follows) stays in the manifest, so drawing it differently
changes no version.

A stage is the same stage in every version where its id is.

## Committed surfaces and deprecation

From 1.0, what a project or another machine relies on is committed, which means held in a snapshot a test checks.
Nothing outside a snapshot is promised.

The committed surfaces:

- the public names of `fact.sdk`;
- the step protocol and the harness protocol;
- the sandbox contract: the build arguments fact passes a project's Dockerfile, and what a project's image must have;
- the `.fact/` files: `project.yaml`, `schedules/*.yaml`, `workflows/<name>.yaml`, `repo.yaml`;
- prompt variables, the shared answer's schema, and the variables of `templates/pr_body.md`;
- the API routes another machine calls on another version: those for runners and pools, the public ones, and a GitHub
  job's exchange of its token.

Routes only the UI and the factory's own processes call are not committed. They change when a task asks for it.

### Removing something committed

- It is removed, or changed incompatibly, only after at least 30 days marked deprecated (`DEPRECATION_DAYS`, one
  constant), with its replacement beside it meanwhile. A changed signature or field is the removal of the old one.
- The mark is in its snapshot, with the date and the replacement. In code it is PEP 702's `@deprecated`, and in the
  OpenAPI schema `deprecated` with `x-deprecated-since`. The snapshot's test refuses a removal that `main` did not mark
  long enough ago.
- The removal is a major version of fact. Breaking changes will be frequent with agents writing the code, and the
  declared range must keep its meaning.

### Telling projects

- The check warns on each deprecated use and names its replacement.
- A worker that loads a version with such uses sends one notice per project and fact version, with each use, its
  replacement and its removal date, emailed to the project's admins once notification email exists. It resolves once a
  loaded version has none.
- The project's settings show a banner, "out of date: update with AI", which opens AI edit with the list as its first
  message.

Updating is one AI edit, so a month is enough. Before 1.0 none of this exists, because it would slow fact down before
its features are complete: the snapshots already catch a break, and what 1.0 adds is time for projects to move.
