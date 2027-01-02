# Project problems

What stops or weakens a whole project, how each problem reaches the banner, Home and the devices, and the refusals a
worker sends when it cannot load a project. The target is in [the spec](../spec/project-problems.md).

## Read from state

`GET /api/v1/projects/{project}/problems` lists a project's problems, computed on each read. Only whoever may write the
project reads it: a `viewer` gets 403, and an anonymous visitor is refused, on a public project too. A project still
onboarding has none.

The list orders errors, then warnings, then info, and within a severity the order of the table below. The UI shows the
first as the one banner on the project's pages, and the others under it once "+2 more" is pressed ([the
banner](#the-banner)).

| Case | When | Severity |
| --- | --- | --- |
| `config_refused` | a worker refused the project's `.fact/`, or the API cannot parse it | error, or warning while a previous version runs |
| `factory_held` | the `fact` range needs a newer fact, or an open factory refusal names the project | error |
| `access_refused` | GitHub refuses fact the project's home or its base: an open `access` refusal | error, or warning while a runner runs the project |
| `no_runner` | no runner of any of its pools is connected; a project with `github` pools alone, or a [quiet one](scheduler.md#a-quiet-project), never has this | error |
| `runner_problem` | a runner holds its slots (Docker down, the project failed or stopped on it) or refused the project; one per machine | error, or warning while another runner of its pool can work |
| `pool_misconfigured` | fact paused one of its pools: a step found its machine not set up for its work ([runner pools](runner-pools.md#runner-configuration-errors)), or a workflow's code raised an error ([run lifecycle](run-lifecycle.md#workflow-code-errors)); one per pool | error |
| `pool_reserve` | a runner paused one of its pools for its usage; one per pool | warning |
| `usage_wait` | a run asking for a slot, or a ready task, is held by [paused harnesses](runner-pools.md#a-paused-harness) alone in every pool that could take it; one per project, naming them, their pools and the earliest end | warning |
| `budget_reached` | the project spent its daily budget today and no admin lifted it ([runner pools](runner-pools.md#daily-budget)) | warning |
| `project_paused` | a person paused the project | info |
| `pool_paused` | a person paused one of its pools; one per pool | info |
| `sign_ins_differ` | a connected machine of one of its pools lacks a harness another one signs in to; one per pool, never of a [quiet project](scheduler.md#a-quiet-project) | warning |
| `default_branch_red` | a repository's default branch has a failed check; one per repository | warning |

`usage_wait` (`api/src/fact/api/usage_waits.py`) reads nothing while no harness is paused. Else it reads what one
pass of the scheduler does: the slot requests, and the first tasks held so, a few pages at most. A pool with no
runner does not count, and one that a person or fact paused makes it none: that pause is its own problem.

`project_paused` carries how many runs and chats are still open (`open_runs`, `open_chats`), which its banner says and
links to. A chat counts by its open planning run.

The API's own read of `.fact/project.yaml` counts for `config_refused` only when the file is missing, does not parse or
does not validate, and only while no worker's refusal says it already. A read that fails because GitHub is unreachable
neither raises nor clears it.

`access_refused` says that GitHub refuses fact a repository, and its banner links to **Check access** in the project's
Settings, before the error. A runner that holds its slots only because it could not load the project is then not listed
as a `runner_problem`: the refusal has the cause. A hold for another reason, such as Docker down, is still listed.

A runner that does not run a pool's project says which of three states it is in (`serving_state` in its heartbeat,
`fact.worker.serving_holds`): `loading` (its first load has not ended: no problem, and no free slot), `failed` (the hold
carries the first line of the load's error, from the first failure on, and says it is tried again) or `stopped` (its
workers ran and stopped, with why). A runner sending no state is listed as any other hold. Which pools were served is
kept in the process alone, so after a restart a pool loads again.

`sign_ins_differ` compares what each connected machine's heartbeat says of its harnesses (`harness_sign_ins`,
`fact.api.project_problem_sign_ins`). A harness that is `missing` or not listed is lacking; a subscription beside an API
key is no difference. A `github` pool never has it.

A `pool_misconfigured` of a workflow code error carries a `refusal` of class `project` with the file and line, which its
banner shows **Fix** from, beside **Resume**. The chat it starts takes the paused pool: a pause never holds a chat.

Two more cases have names in the model, `repository_to_confirm` and `deprecated_config`, but nothing produces them: they
are never listed.

## The banner

Each problem carries its line as data, so the web parses nothing out of a sentence: `headline` (what is wrong), then
what the case has of `file` (a text and a GitHub link), `error` (the whole error), `checks` and `commit` (a red
branch's). `title` says it in a sentence, and `headline` is the title where a case sets no other.

A refused version's file is linked at the refused commit, or on the home's default branch when no commit is known, as
for a config the API cannot read. A workflow code error's is linked at the run's home commit only when the home has that
file: the worker's activity looks in its home clone and the pause keeps the commit (`pool_pauses.home_sha`). A file of a
base, of `stock`, of fact's built-in workflows or outside `.fact/` is named without a link. A machine not set up names
it in the headline, split off the pause's reason by the API (`fact.core.pool_pause.split_machine_reason`).

`ProblemBanner` (`web/src/components/home/banners.tsx`) shows the first problem on one line and "+2 more" for the
others; which is open lives in the page only. Every page banner is a `Callout` with `banner`, whose line
(`ui/banner-line.tsx`) measures whether its text is cut and is a button only then, or while a phone hides its second
action.

A line's actions are an admin's, except **Fix**, for whoever may write. On a red branch, it starts a chat on the failed
checks with the click, or opens the one still open on the same checks (`home/fix-red-branch.tsx`).

On every other problem, **Fix** (`needs-you/fix-button.tsx`) starts a new [chat](fact-chats.md#ai-edit) whose first
message holds the whole error, the commit when known and the factory's fact version. With the person's agent, the prompt
holds the same.

## Stored as notifications

Each problem is also stored as a notification, so that what reads every project's problems does it in a query or two:
Home's rows and the devices. No Inbox lists one, open or resolved, and no count holds it
(`fact.api.project_problem_items.is_problem`): not the Inbox tab, a project's Home, `needs-you-counts` or Insights'
human actions.

Why stored and not computed for each reader: computing one project's problems reads its config and its pools, so Home
would cost more with each project.

A worker's refusal is its own notification. A `factory_held` problem of a refusal is the factory's item, in Home's
Inbox. The API keeps the others itself: created while the case lasts, reopened when it comes back and resolved once it
passes.

| Item's key | Notification type |
| --- | --- |
| `config_unreadable:<project>` | `error` |
| `factory_held:<project>`: a range only a newer fact satisfies, with no refusal naming the project | `error` |
| `no_runner:<project>` | `no_runner` |
| `runner_problem:<project>:<machine id>`: what its heartbeat says | `runner_problem` |
| `pool_paused:<project>:<pool>:<case>` | `pool_paused` |
| `pool_paused:<project>:usage_wait` | `pool_paused` |
| `budget_reached:<project>` | `budget_reached` |
| `project_paused:<project>` | `project_paused` |
| `sign_ins_differ:<project>:<pool>` | `sign_ins_differ` |
| `default_branch_red:<project>:<owner/repo>` | `default_branch_red` |

**One severity.** The stored title and severity are the computed `headline` and `severity`, for a worker's refusal too
(`keep_notifications`), whatever it was sent with. So a refused version is stored as a warning while the previous one
runs, and a runner's problem as an error once no runner of its pool can work.

Each task sync pass brings its project's stored problems up to date; a [quiet project](scheduler.md#a-quiet-project)
gets no pass. When the last run of a paused project ends, `no_runner`, `sign_ins_differ` and a runner's own hold are
resolved in the same transaction (`fact.api.notification_resolve.fell_quiet`), since its runners rightly stop serving
it. Some events bring a project's problems up to date at once:

- a project or pool paused or resumed;
- a runner connecting to a pool, starting or ending a hold there, or a change in how its harnesses sign in;
- a runner's refusal sent or resolved;
- a change in a default branch's checks.

The sync pass is needed because some causes have no event, such as a runner that stops sending heartbeats or a new UTC
day ending a budget's hold.

The same pass sends the daily budget's warning: once a project's spend of the day reaches 80% of its budget, one
`budget_warning` item keyed `budget_warning:<project>:<UTC day>`. It is an Inbox item, as no banner says it. It only
informs, so reading it resolves it, and the key makes it once a day.

## Home's row

`GET /api/v1/problems-to-fix` returns one row for each project with a problem to fix that the person's pages list and
they may write (`access.acts_in`), the most severe project first: the headline and severity of its most severe one, how
many more problems the project has, and since when. `fact.api.project_problems.has_row` alone decides which problems
count as one to fix, beside the rule for their severity: `config_refused`, `access_refused`, `no_runner`,
`pool_misconfigured`, `sign_ins_differ`, `default_branch_red`, and a `runner_problem` while it is an error. "More"
counts every other problem, a pause included, as the banner's "+2 more" does.

It takes three queries at most, whatever the number of projects (`fact.api.project_problem_rows`). Home's Overview and
Home's Inbox show the rows first, in the Inbox under **All** and its severity's filter, and count each as one. The row
links to the project.

A device is told of the same rows ([On a device](gates-and-notifications.md#on-a-device)).

## A red default branch

The `branch_checks` record keeps, per repository an active project has
[confirmed](projects.md#a-repository-is-confirmed-once) (its home included), the default branch's head, whether it is
red, and the failed checks with their links. The problem is read from that record, never from GitHub.

A head is red when a check run concluded `failure`, `timed_out`, `action_required` or `startup_failure`, or a commit
status is `failure` or `error`.

It is read from GitHub again after a webhook about the default branch (a completed check suite or check run, a status, a
push), and by the task sync when the record is missing, older than 5 minutes, or behind the home's last pushed commit.

While a head's checks still run, the record stays as it was, so red stays red until they finish. A head with no check
listed counts only once it is 2 minutes old, and a failed read changes nothing.

## Refusals

A worker that cannot load a project's version sends a notification with a typed `refusal`, so the UI never parses the
error's text. A refusal names its class, the worker, the machine, the pool, the home's commit, the sandbox, and the file
and line when known.

| Class | Fixed in | Addressed to |
| --- | --- | --- |
| `project` | the project's repository | the project |
| `access` | GitHub, which refuses fact a repository | the project |
| `factory` | the factory's settings or version | the factory |
| `machine` | the machine whose worker refused | the projects of that runner's pools |

A refusal of a project's version is keyed `version_refused:<project>:...`. A `factory` or `machine` one is sent keyed by
where and why: `factory_refused:<cause>:<subject>` or `machine_refused:runner:<machine id>:<cause>`.

Why by cause: one cause is one card, however many projects it holds, and a machine's is one per project.

A `factory`, `machine` or `access` refusal sent again after it was resolved is open again with its new text. Otherwise
Docker stopping twice would notify once.

### What a runner sends

A runner sends its refusals through `POST /api/v1/runner/notifications`, with its pool tokens:

- a version's, for a project of its pools only;
- its own machine's, with no project; any other machine id is 403;
- a `factory` one, with no project but naming a project of its pools in the refusal, 403 otherwise.

A `machine` refusal becomes a `runner_problem` item of the project whose pool the refusal names, keyed
`machine_refused:<project>:<machine id>:<cause>`. When it names none of the runner's pools, each project of its pools
gets one, since every project's members must see it in their own banner.

A refused machine can serve several pools of the project. It takes no work of the pool its refusal names and of the
pools its heartbeat holds, and counts as working in its others: Docker down on a machine that also serves a `local` pool
stops only its Docker pool. When the refusal names no pool and the machine holds none, it takes no work of any.

A machine that disconnects with its refusal open is in no pool's list any more. Its problem is judged on the pools its
refusals name; when they name none, it is an error only while no runner of any of the project's pools can work.

### Resolving a refusal

The worker that sent a refusal resolves it once the cause passes, since only that worker sees it pass. No route lets a
person resolve a notification by hand.

| Route | Caller | Resolves |
| --- | --- | --- |
| `POST /api/v1/runner/notifications/resolve` | a runner | its own machine's refusal, with every project's copy |
| `POST /api/v1/runner/refusals/resolve` | a runner | a refusal of a project of its pools, or all of one project with the factory refusals that name it |

A cause shared by several projects stays one item until none of them fails on it. A git failure on one home is the same
card as a network outage.
