# Change sets

How a run's change becomes merged PRs: the checks before the PR, the PR's text, CI and its fixes, classify, and the
merge. What a person's review does is in [reviews](reviews.md).

A change set is one PR per repository the run changed, linked to each other, with a merge order from the project's
config (for example the backend before the mobile app) that the UI shows.

## Checks

The `Checks` step runs the project's commands, such as lint and test, as shell steps in the run's sandbox. Each check is
a stage of its own with its own status, time and attempts.

- Lint fixes what it can by itself, and fact commits and pushes that (`style: lint fixes`) with no agent.
- Every check runs in each round, whatever failed before it. All failures then go together to one fresh fix session.
- The fix session gets the end of each failed check's output, and its whole log as a file in the workspace, outside
  every repository, as a [CI fix](#fixing-ci) does.
- `max_fixes` caps the fix sessions. Then a gate asks a person: Try again loops the checks once more, with instructions
  or without, and Stop stops the run. No PR exists yet.
- A fix session that does not pass asks there too. One whose question a person answered with a stop ends the run
  `needs_human`, and one that errored ends it `failed`.

Why the whole log: a test runner prints its error before pages of captured output, so the end alone can leave the error
out. A test that failed once then left nothing to diagnose, and the run stopped to ask a person for the log.

## The PR's text

fact builds the text from run data, and agents write only the words. `ChangeSet`'s `describe` slot fills the project's
`.fact/templates/pr_body.md`, or a default one, with the title, the summary, the task, its acceptance criteria, the
check results and the assumptions.

- The framework adds the `## Review` section once the change is classified, and a footer with the issue and the run's
  link, whatever the body says.
- A session that implements lists the assumptions it made and says whether it found the spec ambiguous. The assumptions
  are in the description, which becomes the squash commit's body, so they stay in git's history.

### Described again from the final diff

The PR opens with what the sessions wrote before it. Review and CI fixes then change the code, so a step of its own
describes the change again: `ChangeSet`'s `redescribe`, a read-only session with the project's prompt.

- From the final diff and the task it answers the title, the summary, the assumptions that still hold, and a verdict
  with evidence for each acceptance criterion. fact updates the open PR with them.
- It runs once CI is green, before classify, and again once CI is green after a CI fix, a resolved conflict or a rework
  changed the code. A clean merge of the base changes nothing it describes.
- **A criterion it finds unmet waits for a person**, with the criterion as the reason, whichever model classifies and
  even under `merge_all`. No automatic fix follows.
- Without a usable answer the earlier text stays, and that is a reason for a review.

Why: filled from earlier answers, a description said a criterion was unmet after a session had fixed it, and named an
old version number. It is apart from classify, which may later run on a classifier model that cannot write prose.

## How a change set ships

`ChangeSet` opens the PRs, loops CI until it is green, classifies, then merges or waits for a review. Its arguments are
in the workflow's code, so two workflows of one project can ship differently. The project's settings page shows them.

| Argument | Default | What it decides |
| --- | --- | --- |
| `on_green` | `merge` | `merge`: classify, merge an `auto_merge` change set, wait for a review otherwise. `merge_all`: classify, then merge whatever it says, telling nobody. `wait`: no classify, always wait for a review |
| `auto_merge` | on | Off, even a change set routed `auto_merge` waits for a review |
| `merge_method` | `squash` | `squash`, `merge` or `rebase` |
| `classify` | no paths | The `ClassifyRules`: `schema_paths`, `api_paths`, `always_review_paths`, `review_before_merge_paths`, and `review_spec_ambiguous` (on) |
| `redescribe` | none | The session that describes the change again once CI is green |
| `max_ci_fixes` | 2 | Fix sessions for CI |
| `max_base_syncs` | 5 | Base merges per CI or merge loop, before an approval |
| `max_approved_syncs` | 5 | Base merges after an approval |

The project's own `classify:` paths in `project.yaml` are added to the step's: both apply. A path in
`review_before_merge_paths` waits for a person even under `merge_all`, and so do an unmet acceptance criterion and a
change set both the classify session and the classifier ask a review for.

## CI

The run waits for CI on the PR's head commit, without holding an activity. Without webhooks it polls every 30 s.

**The repository's own rules say what a merge needs.**

| The default branch's rules | When CI is green |
| --- | --- |
| Require checks | Every required check passed on the head. GitHub decides the merge |
| Require no check | Every check that runs passed |

- Where checks are required, a required check not reported yet is pending, and any other check is ignored: it holds
  nothing and starts no fix.
- Where none is required, checks can still appear late, after others finish, and nothing names them ahead. So CI has
  settled when every check is complete on two polls in a row.
- A repository with no CI waits for nothing: it requires no check and has no workflow GitHub would run.
- A wait ends after 60 minutes.
- Rules that only ask for a PR or a review require no check, so every check that runs counts.

Why: the repository's owner already said which checks matter, and GitHub enforces it. fact guesses only where nobody
said. A [plan](planning-sessions.md#landing-the-spec) never guesses: it merges as soon as GitHub allows it.

- A check with a conclusion is complete whatever its `status` says, since GitHub can leave a finished one `in_progress`.
- Only the checks fact trusts decide ([security](security.md)).
- GitHub runs no CI on a PR that conflicts with its base. While no check has appeared, the run reads the PR's
  mergeability, and a conflict ends the wait at once.
- A PR whose repository has workflows, but on which no check has appeared after 5 minutes, passes: none of them runs for
  this change.

### Fixing CI

A red CI starts a fresh `ci_fix` session with an excerpt of each failed job's log that shows where it failed, and the
whole logs in its workspace, outside every repository. Its commits are pushed and CI is read again.

- CI is always read again after a fix. One that commits nothing reads it on the same head and counts as used, since a
  person may have run a flaky job again.
- A fix whose question was answered after the branch took its base is not resumed on the stale failure. CI is read on
  the new head, that fix is not counted, and the person's answer goes to the next session.
- The loop gives up when its fixes are used, a fix session does not pass, or CI never finishes. The run ends
  `needs_human` with its PRs open and no gate.

#### CI that failed outside the change

A fix session that finds CI failed for a reason outside the change answers `blocked` and says which temporary cause it
found: `infrastructure` (an outage, a network or registry error) or `flaky_test`, with each test's id, its error and its
job's link. When it is not sure, it treats the failure as a problem in the change. A test the change added or edited, or
whose tested code it changed, is fixed, never called flaky.

- `ChangeSet` then re-runs the failed jobs of the head commit's failed GitHub Actions runs, and waits for CI again. The
  session is not resumed, no person is asked, and the re-run is not counted as a fix.
- At most one re-run per head commit, and no setting changes it. A new head commit may be re-run once more.
- The wait reads the new attempt of each re-run job, never the old failure still listed just after the request.
- CI red again on that commit starts a fix session with the new logs, told the jobs were re-run already. If it blocks,
  it asks a person as any blocked session does.
- A flaky test is filed at once, before the re-run ends: one `fact:idea` per test, naming the test, its error, the job,
  the PR and the run, the CI output quoted as data. An open idea that already covers the test gets the occurrence added
  instead, and an open planned or ready task that covers it means nothing is filed, which the step says. Once the re-run
  ends, its idea says whether the test's job passed. A failure to file never blocks the run.
- The re-run is its own step, `rerun_ci`, showing the cause, the jobs and their links. Its outputs record the cause, the
  jobs and whether CI passed afterwards (`ci_passed`), so re-runs can be counted per project and cause.
- Re-running needs the App's `actions: write`, asked for this call alone ([GitHub](github.md)). Without it, or when a
  failed check is not a GitHub Actions job, the session asks a person at once, and the question says what is missing.
- A dry run never reaches CI: it re-runs and files nothing.

Why: a fix session had no way to re-run a job, so it blocked, was resumed 2 minutes later on the same red CI, blocked
again and asked a person. Up to 17 Dec 2026, 11 of the 12 runs that blocked this way stopped at that gate, and CI was
green at its first read again in 6 of the 8 that read it. It was decided on 17 Dec 2026, as a trial to see whether it
makes PRs more stable, that fact re-runs once itself; CI still runs each test once, and a flaky test is still fixed at
its cause.

### Taking the base

A run merges the base into its branch only when GitHub reports a conflict or refuses the merge as out of date, never
because the base moved. It is a merge commit: a pushed branch is never rebased.

A session resolves the conflicts, then the checks run again, the branch is pushed and CI is awaited. Conflicts left
unresolved end the run `needs_human` the same way.

## Classify

Classify runs once CI is green, so the whole change can be judged. A person's review is not the default: a change set
needs one only when a signal says so.

It is routed `human_review` when any of these holds, else `auto_merge`:

- the implementation found the spec ambiguous, unless `review_spec_ambiguous` is off;
- a path matches `schema_paths`, `api_paths`, `always_review_paths` or `review_before_merge_paths`;
- a published API is broken: a file under `api_paths` lost or changed something;
- the task was closed while the run went on;
- the step that describes the final change found an acceptance criterion unmet, or gave no usable answer;
- a session found a security problem, rates the risk high, or calls the change a one-way door, hard to undo;
- the signals or the session gave no valid answer, so nothing unjudged merges.

Assumptions alone never force a review.

### How it decides

- **Rules first, with no model.** The path globs match the files GitHub lists for each PR, never the workspace's git,
  which the agent controls. The globs come from the version the run runs, never from its branch: a run must not edit the
  rules it is judged by.
- **Then one read-only session** with the project's prompt (`.fact/prompts/classify.md`), the diff, the task, its
  criteria as last judged and the review's result. It answers risk, door and security findings, each with a reason.
- **A classifier model is asked beside it** on the same change sets, asked the same risk, door and security questions at
  the same moment. Alone it decides nothing, and it never fails a run: without its key, or when its call fails or the
  diff does not fit, the `## Review` section says it gave no answer and why. It runs as part of the project's workflow,
  on the project's own key, and what it costs counts in the run. Why: a decision model costs far less than a session,
  but gives no reasons and can be steered by the text it judges, so it never sends a change to a person by itself.
- **When both ask for a review, a person reviews it**, even under `merge_all`. Why: rules on paths flagged most changes
  and were ignored, while the two judges together picked out the few risky ones. Up to 31 Dec 2026 they agreed on 6 of
  the 48 change sets both had rated.
- **Size is no risk by itself**: neither is told that a large change is risky, since a large change is the one a person
  reviews least well. The mistake feared must be named.
- **The two are compared in the PR**: the `## Review` section shows the session's and the classifier's answers side by
  side, each with its confidence and whether it would ask for a review. The session states its confidence itself, so it
  is not a probability like the classifier's, and the section says so.
- **What it writes**: the label `fact:auto-merge` or `fact:needs-review` on every PR, and the `## Review` section with
  the signals, the ratings and their reasons, the assumptions and the findings.

The labels say what was decided, not what happened. A change set that waits after all is relabeled `fact:needs-review`
with the reason, and people are notified only for that label.

A break of a published API is allowed only when the task asks for it, and always needs a person's review, whatever the
project's config says. fact's own repository finds one by comparing its API with a committed snapshot: an addition fails
the test too until the snapshot is regenerated, so every API change shows in the diff.

### Whose decision it is

How a workflow decides to ask for a review is the project's. The factory never reads classify's answer, and another
project may decide another way.

What happened is the factory's. A merged change set records whether it was auto merged or had a human review, and
insights count by that: under `merge_all`, a change that classify wanted reviewed and fact merged unreviewed was auto
merged.

### A deployment approval

A CI job that waits for a person to approve its deployment is not a running check. CI settles without it, and the change
set goes to `human_review` whatever classify and `on_green` say, naming the environment with a link to approve it. fact
never approves a deployment.

The PR merges once it is approved and CI is green with that job included. While an approved PR waits for the deployment
approval, the run says so, with the link to give it, sends one notification, and asks for no second review. A rejected
deployment is a red CI, and takes the fix path.

## Merge

fact merges through its GitHub App, with no agent, once CI is green on exactly the commit being merged. It merges the
PRs in the project's recorded repository order. A change set merged this way notifies no one.

The merge is a step of the run, `merge`, after the wait for review: fact merges an approved PR too. It shows the PRs
with their links, the merge method and the result. A merge that did not happen did not pass, and the step says why: the
check that is not green, the head that moved, or what GitHub answered. Each new merge in a run is a new attempt. The
step's outcome decides nothing: what follows depends on the reason alone, and a refused merge does not end the run by
itself. A merge a person makes on GitHub is no step, since the run did not do it.

| GitHub refuses because | What follows |
| --- | --- |
| The PR is out of date or conflicts | Take the base, push, wait for CI, classify again, merge again: at most 5 times (`max_base_syncs`) |
| Anything else, such as branch protection | The change set goes to `fact:needs-review`, and a person is notified |

A change set still out of date after those base merges waits for a person too. One whose PR still conflicts while CI is
awaited, after as many, ends the run `needs_human`.

Why 5: in a busy repository another PR often lands while CI runs, so a finished change can conflict several times with
nothing wrong in it. The limit only stops a run that would go on forever. It does not tell a base that moved from one
that did not: once the base is merged, GitHub reports a new conflict only if the base moved again.

### No merge queue of our own

fact never builds a merge queue, a merge lease or any other coordination of its runs' merges. Each run resolves its own
conflicts, within its bounded base merges.

A queue in the factory would duplicate GitHub's, stop working as soon as people merge outside fact, and move fact away
from the standard way of working it fits into.

To get fewer conflicts, fact plans and schedules work so that tasks running together overlap little, rather than
serializing their merges.

### GitHub's merge queue

A project whose base branch uses GitHub's merge queue replaces the `merge` slot with the library step `QueueMerge`.
`Standard` keeps the direct merge, and fact's own workflow uses `QueueMerge` once its repository has a queue.

- Once CI is green on the head, it enqueues each PR at that head, then waits without compute until GitHub merges it or
  drops it.
- The queue tests each PR on top of the base and of the PRs ahead of it, so no run merges the base because the base
  moved. Having every run merge it each time another PR lands would cost a push and a CI wait per run and per merge.
- A PR dropped for a conflict or a failed check goes back through the base and CI loop, within the same cap, and is
  enqueued again.
- Several PRs are enqueued one at a time, in the recorded order.
