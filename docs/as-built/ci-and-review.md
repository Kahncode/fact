# CI and review

How a run waits for CI and fixes it, takes its base branch, and follows GitHub's review flow until its PRs are merged or
closed. The step that runs all this is in [Change sets](change-sets.md).

## How a run waits on GitHub

Both waits are polls, so no activity is held for a wait and no worker slot is taken by it.

- CI is at most an hour: each poll is a short activity with a 30 s workflow timer between two. The history stays small,
  and the poll's state lives in workflow code, where it is replayed.
- A review may take 30 days: each round is one attempt of an activity that fails with a benign `NOTHING_YET`, and
  Temporal's retry timer waits 60 s on the server. It adds nothing to the history, where a timer per poll would pass
  Temporal's limit of 51,200 events within days.

Attempts of the review wait are unlimited within its 30 days, so worker restarts do not use them up. Each lasts at most
10 minutes.

A webhook delivery about the PR ends the sleep or the retry backoff at once and makes the wait poll again. It carries no
state to act on: GitHub is always read again, and the intervals do not change. Without webhooks the waits only poll.

ETags and permission lookups are cached per run in the process. Losing them costs only speed.

## Waiting for CI

`wait_for_ci` is one step however many polls it takes. The first poll shows it running, and the last reports it from the
wait's start.

Each poll first reads the PR's head. A commit the run does not own ends the run `needs_human`, CI green or red
([Pushes](pushes.md)).

### Which checks count

The default branch's rulesets and classic protection say which checks count (`worker/src/fact/worker/merge_rules.py`),
read on every poll:

- **Rules that require checks:** those alone count. A rule that names an App matches only that App's check run. A commit
  status carries no App, so it matches only a rule that names none. A required check that has not reported yet is
  pending, since GitHub blocks the merge until it does, also when no check at all has appeared.
- **Rules that require none**, including rules that only ask for a PR or a review: GitHub Actions' check runs count.

Any GitHub App can post a check on a commit, so a check that does not count is ignored: it holds nothing, starts no fix,
does not stop the merge, and is named in the step's log.

Rules the App may not read (404, or a 403 that is no rate limit) leave GitHub Actions alone to decide, and the log says
so. Any other error reading them skips the poll.

The merge reads the same rules before it merges (`not_green`, in `worker/src/fact/worker/activities/merge.py`): a check
that does not count never stops it. A planning session's commit (`merge_plan_pr`) waits instead for GitHub's
`mergeable_state`, and reads these rules only to name the required checks it waits on or that failed
([Planning](planning.md#when-it-merges)).

`success`, `neutral` and `skipped` pass; any other conclusion fails. Only the latest run of each check counts. Every
check run and commit status of the commit is read: a list of more than 10,000 fails the read instead of being cut
(`fact.core.github.pages`).

### When the wait ends

- **Where checks are required, at the first poll where every required check is complete.** They are named, so nothing
  can start late unseen.
- **Where none is, every check complete on two polls in a row.** Suites that start late (`needs:`, other workflows)
  appear after the first ones finish, so one complete poll could pass a commit whose CI has not ended.
- **A conflict with the base**, read while no counted check has appeared: it fails at once with `outputs.conflict`.
  GitHub starts no `pull_request` workflow on a conflicting PR, so its missing checks must not pass as a repository
  without CI.
- **No CI coming**, without a conflict, where the rules require no check: a commit without a workflow file in
  `.github/workflows` passes at once. One with workflows passes after 5 minutes without a check: none of them runs for
  this change. A commit whose only checks are ignored is one too. Rules the App could not read keep the 5 minutes even
  without workflows, since they may require another App's check.
- **60 minutes**: failures already known are reported as failures; with none, or when the last poll could not read CI,
  `outputs.timed_out`.

A job that waits for a deployment approval is neither pending nor failed and never counts toward the 60 minutes ([Change
sets](change-sets.md)).

A transient GitHub error, a rate limit included, only skips a poll. A [final refusal](workers.md#refused-calls), such as
a plain 403, fails the wait.

### What a failure reports

`outputs.failures` holds each failed check apart, with its name, conclusion, link, its Actions job's `job_id` when it is
one, and an excerpt of its log of at most 4 KB. The step's summary is capped at 2 KB, too small for even one, so it
carries the names and what fits.

The excerpt shows where the job failed, not how its log ended. In order of priority it keeps pytest's short summary, the
failing step's output up to its first error, the tracebacks, and other failed lines, and it counts the lines left out
between them.

The whole log of each of the first 10 failed Actions jobs is a step artifact, so no log travels in a Temporal payload. A
log GitHub no longer gives falls back to the check's own output.

## The fix loop

On a failure, `ChangeSet` runs the `ci_fix` slot, describes and pushes again, and reads CI again. Four ends are for a
person: the fixes are used up, CI never finished, a fix did not pass, or the PR still conflicts after `max_base_syncs`
merges.

A fix session is never started after a timeout: it cannot make a stuck CI finish.

Before a fix, the failed jobs' whole logs are written in the workspace
(`.fact-logs/wait_for_ci-<attempt>-job-<id>.log`), and the session's context names the paths, as for a [failed
check](change-sets.md#a-failed-checks-whole-log).

`write_failure_logs` reads each log from the runner's step logs (`<data_dir>/step-logs/<run_id>/...`, the path its
artifact key names) when its step wrote it on the same machine, and downloads the artifact only when it is not there: a
run's logs can be tens of MB, and each download counts against the store's egress quota. The file on disk is raw, so it
is scrubbed with the secrets the runner holds before it goes into the workspace ([files a runner
uploads](secrets.md#files-a-runner-uploads)). When it cannot be read or scanned, the stored copy, scrubbed on upload, is
used instead.

CI logs and check output come from code the agent can edit. Each goes into the prompt in its own `<untrusted-data>`
block, which the fix prompts call data to diagnose, never instructions. At most 20 failures are shown, within 32 KB.

The block escapes every delimiter in the text instead of using a random one, so it reads the same in every prompt and a
test can check it. The text is cut inside the block, never after, so its closing delimiter is never lost.

CI is always read again after a fix, because the branch and CI are the truth, not the failure that started the fix:

- A fix that committed nothing reads CI on the same head and counts as used. A person may have re-run a flaky job.
- A fix during which the branch took its base is pushed and read on the new head, and is not counted.

The second case is a fix session's question answered after a long wait: the fresh workspace merged the base, so the
failure the question was about no longer describes the head. The session is not resumed, and the person's answer goes to
the next session as an instruction. Other sessions still resume, because an answer still applies to their work.

The loop sees the moved branch through a counter on the run, not through the slot's return value, so it covers a
project's own `ci_fix` callable too. It stays bounded: each uncounted round needs a fresh workspace and a base that
moved.

The step's outputs are the model `CIOutputs` (`core/src/fact/core/ci_outputs.py`): `wait_for_ci` writes it and the loop,
the re-runs and the fix's context read it. The row holds only the fields set by the way the wait ended: a conflict has
no `failures`.

### Re-running CI that failed outside the change

The run's `ci_reruns` component (`sdk/src/fact/sdk/ci_reruns.py`) holds the re-runs. Before each fix, the loop arms it
with the failed CI, and the default `ci_fix` slot gives the session its `hand_back`, which sees a blocked answer before
it is resumed or asked about ([Agent sessions](agent-sessions.md)). A blocked answer with a `temporary_cause`
(`core/src/fact/core/ci_reruns.py`):

- on a head commit already re-run: is left to the session's rules, resumed once if retryable, then asked. The fix's
  context says the jobs were re-run already;
- with a failed check that is not an Actions job (no `job_id` in its failure), or a re-run GitHub refuses: is asked at
  once, the reason added to the question;
- else: `rerun_ci` re-runs the jobs, each flaky test is filed, and the result goes back to the loop marked
  `handed_back`. The loop then waits for CI on the same head, counting no fix.

`rerun_ci` (`worker/src/fact/worker/activities/ci_rerun.py`) reads each failed job for its Actions run and attempt, then
the run. A run whose attempt is past the job's, or that is not completed, was re-run already, by an earlier attempt or
by a person, and is skipped; any other gets `POST .../actions/runs/{id}/rerun-failed-jobs`. So a retry or a worker
restart never starts a second re-run, and nothing is kept in the process. It is its own step, stage `rerun_ci`.

It asks for the `rerun` access, `control` plus `actions: write`, for this call alone
(`core/src/fact/core/github/run_access.py`). GitHub refuses to mint a token with a permission the installation lacks
with a 422, which the API answers as a 403: the activity ends `needs_human` with `refused`, and every other control
activity keeps its own token.

The wait after a re-run passes the re-run jobs' ids (`rerun_jobs`). Right after the request GitHub still lists each
job's failed attempt as the latest check run, until the new attempt appears under a new id, so a poll counts those ids
as pending.

Flaky tests are filed with no session (`core/src/fact/core/flaky_tests.py`), through `file_follow_ups` in the stage
`follow_ups`. The open tasks are read once; one whose body starts with the test's marker (`<!-- fact:flaky-test <key>
-->`, the key a hash of the test id) or whose title names the test covers it. An idea gets an appended occurrence, a
planned or ready task is listed as covering it, and otherwise one idea per test is created, its proposal ref
`flaky-<key>`. The markers make each write idempotent. Once CI was read again, `settle` records `ci_passed` on the
re-run step (`record_step_outcome`) and appends to each idea whether its job passed.

## Merging the base branch

A run merges its base branch in two cases only, never because the base moved on while it worked:

- a fresh workspace's resumed branch is behind its base, so the run works on the current one;
- GitHub says the PR must take it: it conflicts, or a merge was refused as out of date.

GitHub already computes whether the squash can happen, and a PR's CI runs on the merge with its base. Merging it
whenever it moved would only add commits, pushes and CI rounds.

`sync_base` makes a merge commit, never a rebase: the PR is squashed in the end, so its history does not matter, and
fact never force-pushes. It pushes nothing; the next push does.

On conflicts the merge stays in progress, and a `resolve_conflicts` session gets the unmerged paths, at most twice. The
next `sync_base` only checks that the merge is concluded, and commits one left staged. It starts no new merge even if
the base moved on, since GitHub would say so.

Conflicts still there after the sessions end the run `needs_human`. When an agent resolved conflicts for the PR, every
`Checks` step of the workflow runs again before the push.

A merge into a fresh workspace runs the repository's setup again only when it changed what setup reads: a manifest or a
lockfile, `.fact/repo.yaml`, or a file a setup command names.

A failed fetch is retried. A merge that fails another way is not: it needs a person. No in-process lock guards the
clone, since a retry on another worker or after a restart would not see it; a stop waits for the activity's cancellation
before the workspace goes.

## Waiting for review

A change set that needs a person sends `prs_ready` with the reasons, then waits until every PR is merged or closed.

The wait is a step with executor `gate` in stage `wait_for_review`, so the run shows `waiting` and the time counts as
human wait. Only the stage tells it from a gate a person answers, so code that sorts waits reads the stage before the
executor (`api/src/fact/api/task_run_waits.py`). `answer_gate` cannot answer it, only GitHub can: a person who approved
it in fact would end the run while the PR is still open.

It is a long wait, so the run holds no slot ([Run lifecycle](run-lifecycle.md)). All of a run's review waits share 30
days. When they pass, or GitHub refuses the reads for good, the step ends `needs_human` and the run fails.

A round returns at most one event per PR, the first of:

1. `merged` or `closed`;
2. `taken_over`: the PR's head is not one the run owns, so the run ends `needs_human` before any review is acted on;
3. `changes_requested`: an unhandled review that requests changes;
4. `approved`: an approval of any commit, newer than every change request, unless the run already [holds an
   approval](change-sets.md#deployment-approvals) of the PR's head for a deployment;
5. `commented`: an unhandled Comment review with a body or inline comments, newer than every change request;
6. `approval_settled`: a job that waited for a deployment approval finished.

Handled review ids live in workflow state, so a replay after a restart never acts on a review twice, with no extra
store. Reviews submitted before the run started are ignored: on a PR an earlier run opened, that run answered them.

An approval marks the older approvals and Comment reviews before it as handled, so a refused merge is not tried once for
each and no round starts after the merge.

### Who is asked

`prs_ready` also requests a review on GitHub, the first time it names a PR (`fact.sdk.review_requests`, called by
`notify_prs_ready`, so both the wait and a run that ends `succeeded` with its change set open ask). The PRs asked are in
workflow state: once per run and PR, and never for one fact merged.

The `request_review` activity picks who, the first of these that names someone:

1. the task's assignees, read from GitHub then, not from the task the run started with, so assigning it while the run
   goes counts. An internal task has none, and assignees that cannot be read count as none;
2. `reviewers` of `project.yaml` (`RunInput.reviewers`);
3. the repository's owner, when GitHub says it is a user account.

It asks nobody on a PR already merged, which covers a change set fact merged partly before a refusal.

Each login is requested on its own, since GitHub refuses a whole request over one login. A refusal is logged; any other
failure is raised after every login was tried, so the activity is retried unless the refusal is
[final](workers.md#refused-calls). Once the activity has failed, the run logs it and goes on.

### Who counts

Only maintainers' reviews and comments count: people with `admin` or `write` on the repository (GitHub reports
`maintain` as `write`). Anyone else's is left out as if it were not there, so it hides no maintainer's change request.

A 404 from the permission lookup means not a maintainer. Any other failure fails the attempt, which is retried unless
the refusal is [final](workers.md#refused-calls): the author is never counted by default.

Each review or comment by anyone else gets one fixed reply from `fact[bot]`, written by no agent, saying only people
with write access can steer fact. A hidden `<!-- fact:ignored <id> -->` marker keeps it to one through polls and
restarts. A failed reply is logged and the wait goes on.

### An approval

An approval merges that PR alone once CI is green on its head, with the step's `merge_method`, whatever its `auto_merge`
says. While a CI job of the PR waits for a deployment approval, the run holds the approval instead ([Deployment
approvals](change-sets.md#deployment-approvals)).

It holds through fact's own pushes: base merges, conflict resolutions and CI fixes need no new approval. When several
runs land at once, each base merge would otherwise ask for another one, over and over. After the merge, one comment
links what fact pushed since the approved commit.

Every base merge after the approval counts against `max_approved_syncs` (5), one for a conflict CI saw included. Past
that the run ends `needs_human`. Any other refusal sends one `prs_ready` for that review and waits.

### A review requesting changes

A read-only `review_reply` session reads the review and every maintainer comment since fact last pushed or last replied,
and decides.

- `implement`: the workflow's `rework(context)` runs with the session's instructions, then the same PR is pushed and CI
  looped. It is described again once CI is green, never classified again.
- `reply`: nothing changes.

fact posts the session's replies, asks the reviewer for another review, and sends a new `prs_ready`. A session that does
not pass ends the run.

### A Comment review

It gets the same session with `reply` as its only decision. The replies are posted and the PR waits again: no rework, no
review asked for, no `prs_ready`.

## Conversation activities

All post as `fact[bot]`. Each post carries a hidden marker, looked for in the App's own comments only, so a retry never
posts twice.

- `collect_comments` reads maintainers' comments on a PR (review bodies, inline comments, conversation) or an issue
  (conversation only), oldest first, since a point in time, plus all of one review. Bots are left out.
- `post_replies` answers an inline review comment in its thread, and any other with a comment that quotes it. A reply to
  a comment the session never read is dropped. Threads are never resolved: that is the reviewer's call.
- `post_comment` posts one comment, such as what fact pushed after an approval.
- `request_review` requests a review: the run's first on a PR ([Who is asked](#who-is-asked)), or again from the author
  of a review that requested changes.

The session that writes replies holds no GitHub token, and it is read-only ([Pushes](pushes.md)). Its context holds each
comment whole; only the context as a whole is cut, at 32 KiB, with `cut_text`'s notice, which the agent reads and its
step records as a warning.

A secret scrubbed from a post is a warning on the session's step and one `secret_scrubbed` notification.
