# Workflow versions

How a project's `.fact/` becomes a pinned version that runs, how a new one takes over without a restart, and what
happens to one that cannot load. The processes that serve versions are in [workers](workers.md); a new version of fact
itself is in [upgrades](upgrades.md).

Why versions are pinned: [Pinned runs, with Worker Versioning](../adr/2026-11-25-pinned-runs-worker-versioning.md) and
[Runs never move to another version](../adr/2026-11-29-runs-never-move-to-another-version.md).

## What a version is

A project version is one factory commit with one `.fact/`. Its build id is `<factory SHA, 12 characters>+<config
version>`, or `unknown+...` when the factory is not a git checkout.

The config version is the git tree hash of `.fact/` at the loaded commit. Two commits of the home with the same `.fact/`
share it, so a commit outside `.fact/` makes no new version.

Why 12 characters: two full SHAs would not fit the 64-character `worker_version` column. The config version must be
exact, while 12 characters identify a fact build.

Each project is one Temporal worker deployment named `wf-<project>`, polled on the queue of the same name, with default
behaviour `PINNED`. A run stays on the version it started on.

A run records its version at its start: `worker_version` (the build id), `home_sha`, `config_version` and
`fact_version`. A run's first workflow task decides its version, so a run started just before a switch may still land on
the new one.

## Loading a project

A runner loads the projects of its pools (`worker/src/fact/worker/loader.py`). A project's home is its repository that
holds `.fact/`.

1. **Head.** The home's default branch SHA comes from asking its remote for `HEAD`, so a renamed default branch is
   followed.
2. **Checkout.** The home is cloned detached at that SHA in `<data_dir>/pinned/projects/<project>/<sha>`, and reused
   when it is there.
3. **Range.** `.fact/project.yaml` is read, and a `fact` range that excludes this fact version refuses the project
   before anything is imported.
4. **Base.** A home that extends a base is laid over it (Extending a base, below).
5. **Check and import.** The rules of `fact.sdk.check` run before and after the workflow files are imported; then the
   hooks and the scorers are imported and checked. Last, ty checks the types of all three ([types](workflows.md#types)),
   in a thread, so the worker serves on meanwhile.
6. **Sandboxes.** On a pool this runner runs `docker`, a workflow's `sandbox_args` that weaken the isolation refuse the
   version unless the pool's entry allows them, then the images the workflows name, else the stock image, are built and
   checked for what fact needs ([sandboxes](sandboxes.md#images)).

Each process clones into a folder of its own (`.<sha>.<pid>.clone`) and renames it into place, so a clone cut short is
never taken for a checkout. A process that finds the checkout already in place uses that one.

git reads the home with the machine's own git login first. When GitHub refuses it, the runner asks the API for a read
token of the home, from the same route as a base's ([runner access](runner-access.md)), and runs the command again with
it (`worker/src/fact/worker/remote_git.py`). This holds for the three commands that reach the home: `ls-remote`, `clone`
and the `fetch` of a later commit, at the runner's start and in every config round.

The token is in that one command's environment, never in its arguments or the clone's `.git/config`, and it is redacted
from git's output. When the API gives none, or GitHub refuses it too, the project is refused for `access`, naming the
repository.

Why the machine's login first: a runner on a person's machine reads what that person can, and a public home needs no
token.

git runs with `core.longpaths` on, because under a deep `data_dir` a clone's own files pass Windows' 260-character
limit.

A runner serves the version on every pool of its project it has a token for (`worker/src/fact/worker/version_pools.py`),
`local` when the home has no `.fact/project.yaml`. The sandboxes are checked for each. A version one of them could not
run is refused on that runner, and the refusal names the pool. Why: a run may be given a slot on any of them.

A project with no workflows loads, logs `no_workflows` and starts no worker.

### Workflow modules

Each file of `.fact/workflows/` is imported in a package unique to the project and the version, through a meta path
finder. Files starting with `_` are not loaded as workflows: they are helpers a workflow imports relatively (`from
._classifier import CLASSIFIER`), and the check imports them the same way. A file's name becomes its module's, and two
files mapping to one name are refused.

Why a meta path finder: Temporal's workflow sandbox imports the module again by name for every run. Adding checkout
folders to `sys.path` would make every project's `standard.py` clash. Passing the modules through the sandbox would
share one module between runs and lose the isolation of workflow code.

Only `fact`, `pydantic`, `pydantic_core` and `rich` pass through the sandbox.

The modules are named by the home SHA, or by the config version when the home extends a base, since one home SHA can
load on two bases.

### Project hooks

The hooks (`.fact/hooks/*.py`) are imported in one package with the workflow modules, so a hook imports the project's
workflows relatively and gets the very classes its version registers. `route.py` is required, and the check calls
`route` on sample tasks.

Each version's workflow worker also serves `fact.hook`, a framework workflow made for that version. It takes a hook's
name and input, calls the pure function in workflow code with no activity, and returns the result with the version's
build id. The API calls it to route a task ([run start](run-start.md)). It serves `fact.prepare_session` too, which
prepares a chat's session before its first message ([Interactive sessions](interactive-sessions.md#prepared-sessions)).

An unknown hook, a raise, or a result that is not a workflow of the version fails it at once, naming the cause.

Scorers (`.fact/scorers/*.py`) load beside the workflows, each served as the workflow `scorer-<name>` ([experiments and
benchmarks](experiments-and-benchmarks.md)).

## Extending a base

A home whose `.fact/project.yaml` has `extends` is laid over its base before anything is checked. Why a base and not a
copy: [Projects extend a base](../adr/2026-12-13-projects-extend-a-base.md).

`extends: stock` is fact's own `.fact/` at the factory SHA of the generation loading it. `extends: {repo, ref, path}` is
any repository, at the SHA its ref names.

The base gives its `workflows/`, `scorers/`, `hooks/`, `prompts/` and `templates/`. The home's whole `.fact/` goes over
them, so a home file replaces the base's at the same path. `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/`
are only ever the home's.

A base that itself extends another, or that lacks its folder, is refused as the project's to fix.

The combined `.fact/` is written once, in the home clone's `.git/fact-extends/<config version>/`, and then checked,
imported and served as any other. Its config version covers the base's tree and the home's together, so a base that
moves makes a new version. A home with no `extends` keeps its plain one.

Why a copy and not an overlay at import: the check and the loader read one ordinary folder, and it goes away with the
clone.

Bases live in `<data_dir>/repos/bases/`: a bare repository per base, and each base tree extracted once by its hash.

git reaches a base with no credential of the machine first. Only when GitHub refuses does the runner ask the API for a
read token, from the App installation of the home's own account and narrowed to the base. The API answers 403 for a base
of another account or out of the App's reach, and the project is then refused for access.

Why that order: a public base then needs no API call and is not limited to the App's reach.

At run time a prompt, schema or PR template the home's clone lacks is read from the version's combined `.fact/` on the
runner, so a workspace never fetches the base.

A generation records each version's base SHA, so a restart loads every version, draining ones included, on the base it
was made current with. `stock` is not recorded, as the generation's factory SHA already says it. A GitHub runners job
resolves the base again.

## New config versions while running

A change to `.fact/` merged on the home's default branch needs no restart. The worker that makes its versions current
runs a config round every `worker.config_poll_seconds` (30 s) (`worker/src/fact/worker/config_versions.py`).

Each round asks the head of each project's home, and of its repository base once per round however many projects name
it. A project is settled at its home SHA and its base's SHA together.

When the head moved, the round first reads the `.fact/` tree hash at the new commit in the current version's clone. The
same tree on the same base loads nothing.

Otherwise the new version is loaded and checked, its workers start beside the old one's in the same process, and it is
made current. New runs start on it; the old version is draining.

The old version's workers stop once Temporal reports it `DRAINED`, or does not know it. Temporal checks drainage every
few minutes, so they stop a few minutes after its last run ends.

Why Temporal decides: it is the source of truth for pinned runs, and being late only delays a worker's stop.

A home that moves back to a draining version makes it current again on its running workers. A new commit on a project's
repository base makes a new version the same way.

Only the newest generation's worker watches. It asks again at each round whether it is still the newest; an older one
only drains.

A generation records each swap, with the replaced version under `draining`. After a restart that version is loaded
again, never made current, and served until drained.

No error ends the watch: a failing round is logged and the next one runs. Each round ends by starting again the workers
of any served version that has none (`version_workers_restarted`, at error level).

Workers are kept per project and build id, so stopping one version never stops another's.

### With GitHub webhooks

With webhooks on, the API records the head of each `push` to a home's default branch and to a base's ref, and the round
reads that record with the project registry. A recorded head that changed is loaded in that round.

`git ls-remote` then runs per home and base only every `worker.config_fallback_seconds` (300 s), in case a delivery was
lost. The record read at that moment becomes the baseline, so an older record never replaces a newer head.

A base the API has no record of yet is asked every round. With webhooks off, as under `fact dev`, every round asks every
home and base.

### Repositories a version names

A runner has the API record the repositories the loaded version's `project.yaml` lists, and its base. A repository it
adds waits for an admin to confirm it in Settings and gets no token until then; the version is served all the same.

With them it reports [the harnesses the version's workflows need](scheduler.md#which-harnesses-a-run-needs) of a runner
pool.

The API not answering either call counts as a machine failure and is tried again at the next round.

### Making a version current

A version is made current with up to 10 tries, and at start the process exits if it cannot. Temporal is told to ignore
the queues the new version does not poll yet (`ignore_missing_task_queues`).

Why: a new generation's runner may no longer serve a pool the previous one still polls. Without the flag Temporal
refuses the new version, and the upgrade never completes.

Each version made current resolves the project's open refusals and releases the routing holds that another version
answered ([run start](run-start.md)).

## Refused versions

A version that fails to load is refused: the current one stays, the failure is logged, and one `error` notification says
why, with the file and line when known. Every other project keeps running.

Each refusal is classed where it is raised, by where its fix is made (`core/src/fact/core/refusals.py`).

| Class | Examples | Tried again |
| --- | --- | --- |
| `project` | The check fails, `project.yaml` is invalid, a workflow's refused `sandbox_args`, no `.fact/`, a named sandbox without its folder, a failed build, an image lacking what fact needs in a sandbox, a `fact` range below this version | At the next commit or restart |
| `access` | GitHub refuses the home or its base, with the API's read token too | Every round |
| `factory` | A `fact` range above this version, two projects sharing a home | At the next commit or restart |
| `machine` | Docker down, a git, network or file failure (a folder the runner may not write), ty missing or failing | Every round |

A `project`, `factory` or `access` refusal is notified at once. A `machine` one is only logged until the same commit
failed 3 rounds in a row; a runner that serves no version of the project shows the cause in its hold from the first
failure ([project problems](project-problems.md)). A version that loads but cannot be made current counts as a `machine`
failure.

A failed image build is not repeated every round, as a commit has to fix it. Its notification is keyed by the version
and not by the message, so changing build output does not notify again.

A project refused when the worker starts is watched too, and its first version that loads is made current. The
generation records the projects a commit refused, so the API holds their tasks and answers 409 to a start.

A refused new version of a project that has a current one holds nothing, as the current one still serves it.

### Who is told, and when it is resolved

A `project` or `access` refusal is addressed to the project (`version_refused:<project>:...`). A newer refusal of a
project resolves its older ones, and a version made current resolves them all.

A `factory` refusal is addressed to the factory, and it and a `machine` one are keyed by where and why
(`factory_refused:...`, `machine_refused:...`), so one broken machine sends one notification however many projects it
refuses. The API records a `machine` refusal as a `runner_problem` of the project it concerns, or of each project of the
runner's pools ([project problems](project-problems.md)).

The worker that sent a keyed refusal resolves it once no project fails on it any more. A restarted worker remembers
nothing it sent, so after its first round it resolves those that nothing fails on now.

### Two projects sharing a home

Two projects with one home are refused: the second one, in whatever order they are checked, while the first is served.
The comparison is made again before any worker of a new version starts, by home and by build id.

Why: the SDK polls a queue once per build id in a process, so one of the two would never get a worker.

## Projects added and deleted

Each round reads the project registry. A project created since is watched from then on.

A project the registry no longer lists is dropped: its workers stop in that round, current and draining, then its pins
are deleted, then it is forgotten in the generation record. Nothing drains, because the API refuses to delete a project
while one of its runs is open.

Its Temporal deployment goes with the project's namespace, which the API deletes.

A removal that fails (a file still held on Windows) is tried again every round, while the other projects are served as
before. A project registered again meanwhile is no longer removed.

Each round reads what the worker keeps on disk before it reads the registry. A project registered in between is then
never taken for a deleted one, and a removal that a restart cut short is finished. The record is forgotten last for the
same reason.

A hosted runner has no `fact cleanup`, so this is its cleanup.
