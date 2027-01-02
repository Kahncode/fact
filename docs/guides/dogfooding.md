# Dogfooding

How to run fact on its own tasks: pin a version, follow `main`, upgrade, stop, restart a task, clean up, and recover
from a run that goes wrong. How it works inside is in [Upgrades](../as-built/upgrades.md) and [The fact
command](../as-built/factory-cli.md).

**The running factory is never the code an agent edits.** It runs from a pinned checkout under `<data_dir>/pinned/`, and
agents work only in clones under `<data_dir>/workspaces/`. The runner refuses a workspace inside the pins or inside the
running checkout.

Set up the machine first: [Development](development.md).

## Pin a version and run it

1. Pin `main`, or any branch, tag or SHA: `uv run fact use main`. It checks the version out apart from your source tree,
   builds its environment and UI, and copies this tree's `.env` and `fact.local.yaml` into it.
2. Run it: `uv run fact dev --pinned`.
3. Open the URL `fact dev` prints.

The pinned factory reads the pin's own `fact.yaml` and its copies of `.env` and `fact.local.yaml`. After changing one by
hand, pin again. `uv run fact runner join --dev`, `configure --dev` and `uv run fact dev --configure`, run in this tree,
update the pins themselves.

Connect fact's own project as any local one ([Set up](development.md#set-up)): its pool is `fact/docker`.

After merging a change to fact, run `uv run fact use main` again: a running `fact dev --pinned` picks the new pin up by
itself, and runs already going finish on their own version.

To go back, pin an older version: `uv run fact use <older ref>`.

## Follow `main`

```
uv run fact dev --follow main --on version
```

It checks `origin/main` every 60 s and upgrades when fact's version there changes. With `--on commit`, the default, it
upgrades on every new commit. The VS Code launch configuration **fact dev (follow main)** pins `main` first, then runs
this.

It never waits for runs: those already going finish on their version, new ones start on the new one. A failed check or
pin is printed and retried at the next check.

A breaking upgrade (a breaking migration, or a changed `API_COMPAT`) is handled without you: every open run is stopped,
the factory upgrades, and their tasks start again from their branches, unfinished dependencies or not. A run that will
not stop keeps it waiting: stop that one on its page with **Terminate at once**.

Everything `fact dev` says is also in `<data_dir>/run/fact-dev.log`.

## See where an upgrade stands

`uv run fact versions` lists each version, its workers, the open runs it still holds, and whether `origin/main` is ahead
of the pin. A version with open runs is still in use, and the cleanup keeps it.

Plain `uv run fact dev` runs the source tree, for developing fact by hand. Runs pinned to another version wait there.

## Work on a task

1. **Start it** from the project's **Tasks** tab: **Run now** opens the new run's page. **Mark ready** lets the
   scheduler take it instead.
2. **Follow it** on the run's page: what it waits on, the graph, and each step's log and transcript live. **Stop** (with
   a reason) and **Add instruction** are there too.
3. **Answer what waits on you** from the **Inbox**. A question the agent asked is also on the issue, where mentioning
   the App answers it. **Notify this device**, in the user menu, also tells you with the UI closed.
4. **See it merge**: the page shows its PRs, and the run ends `succeeded` with its change set `merged`.

## Review a pull request

fact labels each change set's PR once CI is green. What merges by itself and what waits is in [Change
sets](../as-built/change-sets.md).

- A `fact:auto-merge` PR is merged by fact. You are notified of it only when you started the run yourself.
- A `fact:needs-review` PR is merged too, until 1.0, and nobody is told: its `## Review` says why it was flagged.
- A `fact:needs-review` PR waits for your review when it touches a path of `review_before_merge_paths` in
  `.fact/project.yaml` (deploy, secrets, sign-in, `API_COMPAT`), when its final change does not meet an acceptance
  criterion, or when the classify session and the classifier both ask for a review.
- When the merge does not happen (a check that is not green, a head that moved, or GitHub refusing it, as branch
  protection does), the PR becomes `fact:needs-review`, you are notified with the reason, and the run waits for your
  review.

When the run waits for your review, choose one on GitHub:

- approve the PR, and fact merges it once CI is green on its head;
- request changes, and a session answers in the threads and reworks the change when it agrees;
- merge or close the PR yourself.

## Change `.fact/`

Merge the change (workflows, prompts, project config) on the project's default branch; that is all. The running worker
loads it within about 30 s, without `fact use` and without a restart: new runs take it, and runs going on keep the old
one.

A version that fails `fact.sdk.check` is refused: the project's banner says why, Home has a row for it, and the old one
stays current.

A change to fact itself, anything outside `.fact/`, needs `fact use main` or `fact dev --follow`.

## Stop the factory

Press Ctrl-C on `fact dev`, or run `uv run fact shutdown`, which also works without it. Do it before a reboot.

It stops the processes, not the runs: they carry on at the next `fact dev`, and an agent step resumes its session. There
is nothing to wait for and nothing to cancel.

Killing `fact dev` alone leaves its processes running, and the next one adopts them.

## Restart a task on newer code

1. Stop its run on the run's page, with a reason.
2. Pin the new version: `uv run fact use main`.
3. Press **Done** on the Needs you card of the task's page. The stop held the task, and Run now is off while it is held.
   The scheduler then starts it; **Run now** starts it sooner.

No work is lost. The new run resumes the task branch, reuses the open PR and gets the stopped run's handoff note, which
names the last commit pushed. What a session left uncommitted is pushed as one `wip:` commit, except by a step under a
path limit.

Every run writes a handoff note at its end, however it ends, for the task's next run. A forced stop writes none: see
[Run lifecycle](../as-built/run-lifecycle.md).

## When a run goes wrong

1. Stop it on its page, or stop the factory. `/kahnclaude:fact-diagnose <link>` finds out why a task or a run is stuck.
2. If it does not stop, use **Terminate at once**. It ends the run without a handoff note and keeps the workspace:
   delete `<data_dir>/workspaces/<run id>` by hand.
3. Fix or finish the task by hand with Claude Code in this source tree.
4. Once the fix is merged, pin it with `uv run fact use main`.

A run whose version no worker serves (its pin was deleted) never processes a stop. **Terminate at once** ends it.

A run that ends `failed` or `needs_human` leaves its workspace in `<data_dir>/workspaces/<run id>`, unless a long wait
already removed it. Its commits are on the remote branch, so the task's next run continues from there and reuses the PR.

## Clean up the disk

```
uv run fact cleanup --dry-run
uv run fact cleanup
```

It removes the versions nothing uses and what ended runs left: workspaces, their containers and volumes, old process
logs, unused sandbox images, repository caches no open run can use, artifacts and step logs. The runs' rows and costs
stay. Open runs are never touched, so it is safe at any time, with the factory running or stopped.

Add `--older-than 30d` to keep what more recent runs left: it only filters by time.

The hosted factory deletes a run's artifacts by itself, 30 days after the run ended. On this machine they last until you
run the cleanup.

A folder a file still holds on Windows stays as `.trash-…`, and the next cleanup removes it.

It does not prune Docker's build cache, which carries no label telling fact's builds from others: `docker builder prune`
would remove other builds' cache too.

`uv run fact reset` wipes all of the factory's data and sandboxes, to start from scratch. It refuses while `fact dev`
runs.
