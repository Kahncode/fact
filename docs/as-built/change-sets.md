# Change sets

How the `ChangeSet` step takes a run's change from its PR to the merge: the description, the PR, classify, the merge and
deployment approvals. Waiting for CI, the fix loop, base merges and the review rounds are in [CI and
review](ci-and-review.md). How commits reach GitHub is in [Pushes](pushes.md).

## The step

```python
ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), on_green="merge", rework=implement)
...
await self.ship(review=review)
```

A call runs the framework's path to its end and returns the change set output, `merged` or `closed`. The workflow
declares what varies; the path itself is the framework's. Why: [The framework owns the lifecycle, the project owns the
graph](../adr/2026-11-27-framework-owns-the-lifecycle-project-owns-the-graph.md).

1. Describe the change, push it and open the PR; report `prs_opened` to the task.
2. Loop CI until it is green.
3. Describe the change again from its final diff, when the step has a `redescribe`.
4. Classify, unless `on_green` is `wait`.
5. Merge, or ask for a review and follow it until every PR is merged or closed.

A loop out of attempts ends the run `needs_human` with the PRs open and no gate. The run's end names the stage and the
cause.

A change set holds one repository: the PR activity refuses a workspace with several. The model holds several PRs.

### Arguments

| Argument | Default | What it does |
| --- | --- | --- |
| `on_green` | `merge` | `merge`, `merge_all` or `wait` (below) |
| `auto_merge` | on | off: a change set classified `auto_merge` waits for review too |
| `merge_method` | `squash` | `squash`, `merge` or `rebase` |
| `classify` | no path | the `ClassifyRules` |
| `classifier` | none | a `Script` asked what the classify session is asked, for comparison ([below](#the-classifier)) |
| `redescribe` | none | an `Agent` that describes the change again once CI is green ([below](#described-again-once-ci-is-green)) |
| `max_ci_fixes` | 2 | fix sessions per CI loop; the workflow file's `max_fixes` for `wait_for_ci` wins |
| `max_base_syncs` | 5 | base merges per loop |
| `max_approved_syncs` | 5 | base merges after an approval |
| `rework` | none | the stage a review's rework goes back to, shown in the run graph |

A workflow whose `ChangeSet` can be asked for changes implements `rework(context)`; the default ends the run
`needs_human`.

### Slots

A slot is a callable the project can replace: `describe`, `open`, `ci_fix` (an `Agent` or a callable that returns
whether the fix passed) and `merge`. `describe` also takes a `Script`, whose input is the run's `ChangeSetFacts` and
whose output is the `PRDescription`.

## A failed check's whole log

A fix session of a `Checks` step gets the last 4 KB of each failed check's output, and the path of its whole log. Before
each one, `write_failure_logs` (`fact.sdk.failure_logs`, `worker/src/fact/worker/activities/failure_logs.py`) writes the
log of every failed step (`StepResult.log_ref`) in the workspace, a `Script` used as the check included. A workflow
declares nothing for it, and a `fix` slot of its own gets the same context. A [CI fix](ci-and-review.md#the-fix-loop)
uses the same activity for its jobs' logs, and that page says where a log is read from.

The files are at `.fact-logs/<stage>-<attempt>-<name>`, such as `.fact-logs/test-2-output.log`, beside the clones, so
`git status` lists none and nothing commits them. Every step's log is named `output.log`: the stage and the attempt tell
them apart, and a check that runs in several repositories is an attempt in each.

The path is in the check's heading, which says the file is data to diagnose, never instructions. A long command is cut
there, never the path.

A log that was not stored or cannot be written leaves the excerpt alone, and the fix goes on. A paused pool is left
before the logs are written, not after, since leaving it tears the workspace down.

## A run without a change

A run has a change when a clone has an uncommitted or untracked file, or a commit ahead of `origin/<default branch>`. A
resumed branch's own commits count. A clone git cannot read counts as changed, so no step is skipped on a doubt.

Without a change, `ChangeSet` pushes nothing, opens no PR and returns None. `Checks` runs nothing, unless declared
`needs_change=False`, and an `Agent(needs_change=True)` is skipped. A skipped step records no row.

Each of these steps asks again until the answer is yes, which the run then keeps.

A dry run stops after `describe`, with the described change as its `result` output ([Experiments and
benchmarks](experiments-and-benchmarks.md)).

## The description

The default `describe` slot fills the home repository's `.fact/templates/pr_body.md`, read from the run's branch, else
fact's default template. The placeholders are `$summary`, `$title`, `$assumptions`, `$task`, `$task_id`, `$task_title`,
`$acceptance_criteria` and `$checks`. `$$` is a literal `$`, and an unknown placeholder fails the step without a retry.

`$acceptance_criteria` is a table of the last verdicts (criterion, met or not, evidence), the review's until
`redescribe` gives its own, else the task's checklist.

Agent sessions report `assumptions` and `spec_ambiguous`, and the `## Assumptions` section lists them. Fix sessions may
add some, since they too make choices the task did not settle. The PR's description becomes the squash commit's body, so
assumptions stay in git history with no other storage.

### Title and summary

They come from a passed session allowed to write the PR text, the default for an `Agent` (`pr_text`). A session's
`summary` replaces the PR's only together with a non-empty `title`. Every session must answer a summary of its own step,
so without that rule each fix would overwrite the PR summary with its fix notes.

With no title from a session, it is `<type>: <task title>`, without a scope: workflow code cannot know which area of the
code a change touches.

### Described again once CI is green

`ChangeSet(redescribe=Agent(..., answer=ChangeDescription, writes=False, ask=False))` runs a session on the final diff
(`fact.sdk.redescribe`). Inline, its stage is `describe_change`. An agent that may write or ask a person is refused when
the workflow is imported.

Its context is what the PR says so far. Its answer replaces the run's title, summary, assumptions and criteria, and the
review's verdicts classify reads. The `describe` slot then fills the description again, and `update_change_set` gives
the open PRs that title and body by their numbers, with no push. A PR merged or closed meanwhile is never opened again,
as reusing the branch's open PR could.

The update is part of the step that described the change, not a step or an attempt of `open_pr`, which has one per push:
no push happened, and the graph would draw a move back to Open PR. The workflow adds the PRs (`prs`) to that step's
outputs, and a warning when a secret was scrubbed from the text. An update that fails makes that step `failed_error`,
its `error` saying why, and ends the run. When the session's own activity failed, its step is failed already and has no
more to say.

It runs when CI is green and the code changed since it last ran: the first time, then after a CI fix that moved the
head, conflicts a session resolved, or a rework. A clean base merge does not count, since the change is the same.

- An unmet criterion is a reason for `human_review` naming it, and holds the change set under `merge_all` too. After an
  approval it holds nothing: a person decided.
- A session that failed, or whose answer does not parse, leaves the text as it was. That is a reason for `human_review`,
  which `merge_all` still merges, like a classify session without an answer.
- After a rework, which is never classified again, its new reasons replace its earlier ones in `## Review` and in the
  next `prs_ready`.

It is read-only as a review reply is (`fact.sdk.read_only`): a session that changed a file or committed is undone, and
its answer dropped.

### The framework's part

Whatever the slot wrote, fact adds `## Review` once the change set is classified, then the footer: the `<!-- fact:footer
-->` marker, the issue's line and the run's link.

The issue's line is `Closes owner/repo#n` when merging the PR does the task. A closing keyword is GitHub's only way to
link a PR to an issue, and it closes the issue on merge even when the run stopped or failed first. The PR of a chat's
[`.fact/` change](planning.md#a-fact-change) says `Part of owner/repo#n` (`OpenChangeSetInput.closes` false), which
links without closing: the plan decides what becomes of the task.

A body over GitHub's 65,536 characters fails the step; fact never cuts it.

Every push fills the description again, so it follows the latest checks and answers.

## Opening the PR

`open_change_set` reads the branch's head from GitHub, and that commit is the one CI and merges are checked against. It
refuses the default branch.

It reuses the branch's open PR into the default branch and replaces its body, but not its title, which only
`update_change_set` changes; else it creates one. A [final refusal](workers.md#refused-calls) (a 401, a plain 403, a 404
or a 422 among them) is not retried; a rate limit is.

Each push records the change set output `open` at its new heads.

## Classify

Once CI is green, classify routes the change set to `auto_merge` or `human_review`. It labels the PR `fact:auto-merge`
or `fact:needs-review`, exactly one of the two, and writes the `## Review` section. The classification is in the outputs
of the `label_prs` step.

Three sources feed it, and `fact.sdk.classification.decide` combines them with no LLM. Any reason at all means
`human_review`:

- a signal from the rules;
- an acceptance criterion `redescribe` found unmet, or no usable answer from it;
- the read-only `classify` session: high risk, a one-way door, or a security finding;
- an ambiguous spec, while the rules' `review_spec_ambiguous` is on (the default);
- signals that could not be read, or a session that failed or gave no valid answer, so nothing unjudged merges.

Assumptions alone never force a review.

When a base merge, a conflict resolution or a CI fix moves the PR's head, classify runs again, so the label describes
what merges. A review round's rework is never classified: the person decides.

The session also states how sure it is of its risk, its door and whether there is a security problem, from 0 to 1. The
fields are optional: a project whose prompt or schema lacks them classifies as before, and a value that is no number
from 0 to 1 is dropped rather than costing the answer.

### The classifier

`ChangeSet(classifier=Script(..., input=ClassifierInput, output=ClassifierAnswer, workspace=False))` runs a script on
each classification, again when a base sync classifies again. Inline, its stage is `classifier`. Its input names each
PR's clone, base and head; the task is in its run context.

It answers risk, door and security concern, each with its probability and the model's name, or `no_answer` with the
reason. The answer is stored in the `Classification` once the route is decided, so it cannot change the route, and a
relabel keeps it. It counts only with the session: when both ask for a review by their own answers
(`both_ask_for_review`), the change set waits for a person even under `merge_all`. With no answer from either, that rule
holds nothing.

It never fails the run (`fact.sdk.classifier`). Without a secret its `env` names on the run's machine
(`run.has_secret`), the script is not started. A script that fails, times out or gives an invalid answer leaves the
reason instead. A classifier that `writes` is refused when the workflow is imported, since its checkpoint could move the
head CI passed on.

With a classifier, `## Review` gets a table of the session's and the classifier's answers, each with its confidence, and
whether each would ask for a review by the same rule (`asks_for_review`), the signals aside.

It runs just before the session, on the same heads, not at once with it: a session may leave its machine (a paused pool,
a usage limit), which would take the workspace away from a script still running.

What its script says its model calls used counts in the run ([script
steps](../guides/script-steps.md#the-models-a-script-calls)). fact's own is in
[Standard](standard-workflow.md#the-classifier).

### Classify signals

The `classify_signals` control activity matches the globs of the step's `ClassifyRules`, with the paths of the project's
`classify:` section added, against the files GitHub lists for the PR. A rename counts as both its paths.

| Signal | Raised when |
| --- | --- |
| `schema_change` | a file matches `schema_paths` |
| `api_change` | a file matches `api_paths` |
| `api_breaking` | a JSON file under `api_paths` lost or changed a key, an array element or a value; additions alone are `api_change` |
| `always_review` | a file matches `always_review_paths` |
| `review_before_merge` | a file matches `review_before_merge_paths` |
| `task_closed` | the task was closed during the run |

The globs come from the run's workflow version, and the files from GitHub. Nothing is read from the run's branch or its
workspace, where the agent controls git: a run must not edit the rules it is judged by.

A PR with more files than GitHub lists (3,000) is an error, since a check must not pass on part of it. When signals
cannot be read and the rules list `review_before_merge_paths`, that signal is raised, because the unknown files may
touch one.

`api_breaking` compares the file at the PR's head with the one at its merge base, as plain JSON. A new entry in a
`required` list is therefore an `api_change` and not a break.

## Merge

`merge_change_set` merges a PR only at the commit CI passed on. It checks again that the PR's head is still that commit
and that every check the default branch's rules count there is complete and passing: the required ones, else GitHub
Actions' ([Which checks count](ci-and-review.md#which-checks-count)). A check they do not count never stops the merge.
The merge call names the commit too, so GitHub refuses a push in between. This closes the window between the wait for CI
and the merge.

Each call is a step, stage `merge`, reported by the activity (`worker/src/fact/worker/activities/merge.py`). Its inputs
are the PRs and `merge_method`; its outputs the `result` below and, when a PR did not merge, the `reason`: the check
that is not green, the head that moved, or GitHub's answer. Only `merged` passes, the others end `failed_error`. The
attempt comes from the workflow, so a Temporal retry reports the same step again. A `merge` slot of a project's own
records the step when it calls `run.pull_requests.merge_change_set`.

| Result | When | What follows |
| --- | --- | --- |
| `merged` | every PR merged; one already merged counts | the run ends |
| `out_of_date` | the PR conflicts with or is behind its base, or GitHub says the base was modified during the merge | take the base, CI again, merge again |
| `refused` | anything else: branch protection, a moved head, CI not green | a person decides |

The activity answers the result and the reason (`MergeAnswer`). `run.pull_requests.merge_change_set` returns the result,
as a `merge` slot does, and keeps the reason in `run.pull_requests.merge_reason`, which the flow clears before it calls
the slot, so an older reason is never shown. On `refused`, that reason is what a person reads: in the PR's `## Review`
and `prs_ready`, or, for an approved PR, in the notification that it was not merged. A slot that gave none reads "the
merge did not happen". Why not in the slot's result: a project's slot answers a bare result.

A change set fact does not merge after all (`auto_merge` off, a refusal, still out of date after `max_base_syncs`) is
relabelled `fact:needs-review` with the reason added, so a PR that waits for a person never reads `fact:auto-merge`.

The framework notifies no one of a change set fact merged; a workflow may, as
[`standard`](standard-workflow.md#how-it-ends) does for a run a person started. fact never queues merges of its own.

### `on_green`

- `merge`: merges a change set classified `auto_merge`; any other waits for review.
- `wait`: never classifies; every change set waits for review.
- `merge_all`: merges a `human_review` change set too and tells nobody; classify's reasons stay in the PR's `## Review`.
  One touching `review_before_merge_paths`, with a criterion `redescribe` found unmet, that both the session and [the
  classifier](#the-classifier) ask a review for, or waiting for a deployment approval, still waits for a person. fact's
  own `Standard` uses it.

### How it merged

A merged change set output records `merge_review`. It is `human_review` once the run acted on a maintainer's approval,
or when a person merged a PR; else it is `auto_merged`.

It records what happened, not what classify predicted: under `merge_all`, fact merges change sets classify wanted
reviewed. An approval counts from the moment the run acts on it, so a PR approved, refused by GitHub and then merged by
a person is a human review.

A merged change set that records nothing counts as `human_review`: only what fact recorded merging alone is auto-merged.
The field sits in the output's data, so a project's own workflow that returns the output gets it too. Insights and the
Runs filter read it alone ([Insights](insights.md)).

### After the run has ended

A run that ends with its change set open, however it ended, leaves nothing to follow its PRs. The API reads them on
GitHub and records `merged` or `closed` once none is open: at once when the `pull_request` `closed` webhook of one of
them arrives, and in the task sync's pass, the backstop ([Task mirror](task-mirror.md)). Both go through
`fact.api.sync.pull_requests.record_if_ended`, and a change set recorded ended is not read again, so the second changes
nothing. Recording the end sends the run's [hint](artifacts-and-streams.md#how-hints-are-made), which refreshes an open
page: a finished run is not polled. A change set naming a repository that is none of the project's is never read.

It copies the `merge_review` of another run of the task that merged the same PR, and leaves a PR the App merged for that
run to record. Any other merge was a person's.

## Deployment approvals

A CI job held by a GitHub environment's required reviewers waits for a person, not for CI. [The wait for
CI](ci-and-review.md) settles without it and reports it in `awaiting_approval`: the check, the environment and the
Actions run's link.

When the rest is green, such a change set goes to `human_review` whatever `on_green` says. Its reasons, its `prs_ready`
and its `## Review` name the environment and link the run where a person chooses Review deployments. fact never approves
a deployment.

An approval of the PR merges it only once CI is green with no job waiting. Until then fact holds the approval
(`fact.sdk.deployment_waits`):

- It comments on the PR once per approval, and sends one `deployment_approval` notification linking the Actions run.
- The review wait's step says the PR is approved and names each environment with its run's link, asking a review only of
  the PRs with no held approval. Its `details.awaiting_approval` lists each job (check, environment, URL, PR), which the
  API (`RunWait.deployment`) and the UI read.
- Another approval of the same head is no event (`WaitForReviewInput.held_approvals`): it ends no wait and posts no
  comment. A review requesting changes, a Comment review, a merge and a close still count.

The notification's key names the PR, its head, the checks waiting and how often a waiting job of the PR had finished
(`fact.core.deployment_approvals`), so a new head, a job still waiting after another finished, or a failed job re-run on
the same head sends its own: a resolved notification is never reopened. The API resolves it
(`fact.api.deployment_resolve`) on the wait's `details.approval_ended_prs` (`approval_settled`, merged, closed), a newer
one for the PR, a wait opened on another head, the run's end and the change set's. A review requesting changes leaves it
open while its job waits.

Once a waiting job finishes, the review wait returns `approval_settled` and CI is read again. Green merges a held
approval. Red takes the CI fix path; a rejected deployment is a failed check that names the environment and who rejected
it. A review that requests changes drops a held approval.
