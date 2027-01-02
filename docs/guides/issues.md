# Writing issues

How fact's own work is filed as GitHub issues on `Kahncode/fact`: what an issue holds, its labels, its size, its
dependencies, and the commands.

Plan with `/kahnclaude:plan` (its grilling is `/kahnclaude:grill`). Where its issue reference differs, this guide and
[Planning](planning.md) win.

The factory's scheduler starts open issues labeled `fact:ready` (`.fact/project.yaml` has `task_source: {type:
github}`), so the body and labels you write are what a run reads. Use the `gh` CLI for every operation; it infers the
repository from `git remote -v`. fact's own issues are implemented by the factory, not by an implementation skill.

Pull requests are not a way to request work: they are opened by the factory (`fact[bot]`) or by you.

## Writing an issue

**The plan lives in the issue body**, always the latest one. Until a run starts on it, keep it current by editing the
body, not by adding comments. After that, never edit it (below).

Write these sections, in this order: `## Goal`, `## Read first` (exact files and spec sections), `## Do`, `## Out of
scope`, `## Acceptance criteria`.

The factory reads the acceptance criteria from the `- [ ]` checklist under the `Acceptance criteria` heading. Make each
item checkable: an observable behaviour a reviewer can confirm by a test, a `file:line` or a command. Which criteria get
a test is for the [testing rules](testing.md) to decide, not the issue.

Never ask for repeated or loaded runs ("passes 10 times in a row", "20 out of 20 with the CPUs busy"): the result
depends on the machine, the final check cannot confirm it, and passes do not prove a race is gone. For a flaky test, ask
for the cause and its removal instead ("the PR names the cause", "the test passes with the handler's answer delayed by
400 ms").

Create issues only after the person confirmed the breakdown in the conversation, and after the spec changes they rely on
are on `main` ([Planning](planning.md)).

The PR, not the issue, describes the code as built.

## Never edit an issue a run has started

**Once an issue's status is In progress or later, never edit its title, body, labels or links: they are frozen.** No
exception for a small fix or a clarification. The agent works from the text it was given when it started: an edit does
not reach it, and leaves the issue saying something other than what is being built.

When something must change after that:

- new or different work is a new issue, blocked by the running one when it builds on its code;
- a correction the running work needs goes to the person, who can send the run an instruction in the UI or stop it.

**A `fact:ready` issue can start at any second**: the scheduler picks it up as soon as a slot is free and its blockers
are closed. Reading its status and then editing it is a race. To edit one that has not started:

1. Set it `fact:planned`, so no run starts it.
2. Read its status again. If it is In progress or later, put `fact:ready` back and stop: it is frozen.
3. Edit it, read it back, then set it `fact:ready` again.

So file an issue `fact:ready` only when its text is final. While it is still being discussed, it is `fact:planned`.

## Approved mockups

A design a person has looked at and approved is not described again in a task: the task gets the HTML. A description of
it would be built differently.

**The web app's designs are drawn in the [master mockup](../design/mockups.md)**, `web/design/mockups.html`: a new
screen, a new state or a screen changed in place, at desktop and phone width. The person approves it there, and it is
committed with the spec before the issues are filed. Everything drawn in it is the approved design; what is not settled
is not drawn.

The issue gets an `## Approved mockup` section after `## Do`: each screen and state it builds, by its address
(`web/design/mockups.html#run/waiting-at-a-gate`), and for each the HTML to build, copied from the drawn page (a fenced
block, trimmed to what the task builds). The HTML goes into the issue because the mockup keeps changing after the issue
is frozen.

A planning session in fact cannot change `web/design/`. It shows the design as a [page in the
chat](../spec/chat-files.md), at both widths, where the person approves it. The issue carries that HTML in the same way,
and the task that builds it draws it in the master mockup.

The task reproduces the markup, classes, styles and approved copy, translated into the project's components. A
difference needs a reason in the PR, and goes into the master mockup in the same PR, so the mockup and the app agree
once it merges. **Nothing is deleted once built**: the mockup stays the reference.

**A page of the site** is drawn on its own: one self-contained file, `docs/spec/mockups/<name>/index.html`, that opens
from the disk, following [the site's design](../spec/site.md); fonts from Google Fonts are its only outside load, and
figures in it are placeholders. An approved element carries `data-approved="<what is approved>"` (`layout`, `copy` or
"copy not final", `behaviour`); nothing else in the file is binding. The issue carries each approved element's literal
HTML. A revised mockup replaces the file; git keeps the old one. It is temporary: the task that finishes building it
deletes it, so write that deletion into the last task.

## Labels

Every issue that runs gets exactly one of each of the first three groups. A [human task](#work-only-a-person-can-do)
never runs and gets none of them.

| Group | Values | Notes |
| --- | --- | --- |
| `fact:*` | `fact:ready`, `fact:planned`, `fact:idea` | Below |
| Work type | `type:feature`, `type:bug`, `type:chore`, `type:incident` | A parent with no work of its own has none |
| `complexity:*` | `trivial`, `standard`, `complex` | `standard` unless the size says otherwise |
| `priority:*` | `urgent`, `high`, `medium`, `low` | Optional; none means `medium` |
| `type:epic` | | On parents that hold a plan |
| `type:human` | | With `fact:needs-human`, on work only a person can do |

`priority:*` orders the scheduler's starts within the project, each issue by its own label alone. Give a sub-issue its
parent's priority, and offer to raise what a `high` or `urgent` issue waits on.

The labels exist already (**Sync labels**, in the project's Settings tab, creates them): never create new ones.
Committing a planning proposal drops any other `type:*` or `complexity:*`, and every `fact:*` or `priority:*` label the
proposal names, and says so ([Task tracker](../spec/task-tracker.md)).

### `fact:ready` or `fact:planned`

Create a leaf issue, standalone or a sub-issue, `fact:ready` once its text is final, as a run may start it at once.
Create a parent `fact:planned`, unless the person said `fact:ready`.

The person approves a plan by setting its parent `fact:ready`; a sub-issue runs only once every ancestor is ready
([Scheduling](../spec/scheduling.md)). Never set a parent `fact:ready` yourself.

An issue waiting on an answer from the person stays `fact:planned`, with a comment holding the open questions.

### Work only a person can do

**Every step only a person can take is its own issue**, a [human task](../spec/planning.md#human-tasks): a repository
setting, an account, a secret, a manual check in another service. Never leave it as a line in the spec, under another
issue's `## Out of scope` or in a PR body, where nothing tracks it.

- **Look for them in every breakdown**: for each task, ask what a person must do before it can be done, and what a
  person must do after it merged for it to work. List them with the tasks the person confirms.
- **Labels**: `type:human` and `fact:needs-human`, optionally a `priority:*`. Never `fact:ready`, a work type or a
  `complexity:*`: with `fact:ready`, releasing the hold would start an agent on it. Status Todo.
- **Body**: `## Goal`, `## Do` and `## Acceptance criteria`. Read [how to write
  it](../../.fact/prompts/shared/human_task_body.md) first, every time: each step links the exact page to open and
  writes out every value to enter, so the person never has to search. Look the links and values up now, in the
  repository and the service's documentation; the hosted factory's own dashboards are in [Deploy: the
  accounts](deploy-accounts.md#the-hosted-factorys-dashboards). Never write a secret's value.
- **Links**: it blocks a task that cannot be done without it. A step that only makes sense after a merge is blocked by
  the task that merges.
- **Do it instead** when the session can: a setting the person agrees you change now with `gh` is not filed.

The person closes it as completed once it is done, which unblocks what depends on it.

`fact:needs-human` on any other issue is the factory's hold: the factory sets it, only a person clears it, and you never
add or remove it.

fact never writes `fact:running`; a person may delete that label from the repository.

### Status

The status follows the `fact:*` label you set: **Backlog** with `fact:planned`, **Todo** with `fact:ready`. Set it when
you create the issue and whenever you change its `fact:*` label.

Set it only from Backlog, Todo or no status. Never move an issue back, and never touch In progress, In review, Done, Not
planned or Duplicate: runs move it further ([Task tracker](../spec/task-tracker.md)).

## Trivial work

**Do trivial work now, don't file it.** A run costs about 30 minutes; a person in an interactive session makes a
near-trivial change (a few files, obvious tests, no design question) in minutes.

When planning turns up such a change and the session can work in a clean worktree, make it there on its own branch and
open its PR. If an issue exists for it already, take it off `fact:ready` first, with a comment, so no run starts it.

A planning session in the UI never changes code: there the change becomes a `complexity:trivial` task.

## Sizing a leaf issue

Size by the agent's effort, not by concern. The scarce thing is agent time and context, not the number of PRs: every
task costs a run plus CI, and waits for its blockers, so each extra task adds queueing, re-reading of the same context
and a merge to resolve. An agent's quality also drops once one session carries too much.

Plan as few tasks as the work allows, as parallel as it allows, and none larger than one agent can hold.

| Complexity | Size |
| --- | --- |
| `trivial` | Minutes, a few files |
| `standard` | One concern, a run of about 30 minutes |
| `complex` | One coherent area built end to end (a feature with its backend, UI and tests; a page and its components), an hour or two |

Prefer one `complex` task to a chain of `standard` ones when the parts share context.

**Pack** what shares context: the same spec sections, package or components, the same approved mockup, parts where a
later one builds on an earlier one's code. A chain would serialize the runs and re-read the same context. Never split
only for a cleaner history or "one concern per PR".

**Split** when:

- the parts are independent and each is worth at least a `standard` run, so they run in parallel;
- they need different context: different packages or technologies, different spec sections;
- one part waits on a person, an account or a risky decision, which keeps it off the critical path;
- a small foundation others need at once (a scaffold) should go first and fast, so the rest can start;
- the task passes the context budget.

**Context budget.** A task is too large for one agent when `## Read first` has more than about eight files or sections,
when it spans more than two unrelated packages or three spec sections, or when it has more than about twelve acceptance
criteria.

**A big task is ordered.** `## Do` is numbered steps in build order, the stable foundation first, each leaving the
repository green. Each step's checkpoint then pushes, so a stopped or confused run loses nothing and the next run
continues from the branch.

**One PR a person can review in one sitting**, by following its steps. A diff that is mostly mechanical or generated (a
scaffold, components built from an approved mockup) may be larger.

The task ends green (lint, format, tests, CI) with its tests in the same PR, and can be done from its own body,
`AGENTS.md` and `## Read first`.

Count the longest chain in runs, not tasks, and aim for at most three runs in sequence. A chain of small tasks is a sign
to pack them into one.

## Parents and epics

**Always ask before creating an epic or any parent issue, and ask how it goes out.** Never create a parent on your own
judgment. Ask whether it is wanted at all, and whether it goes out `fact:planned` (the person approves the plan later)
or `fact:ready`.

No epic is the default: independent or chained work is standalone leaf issues with blocked-by links. A parent is never
made only to group them.

Work bigger than one leaf becomes a parent issue with sub-issues. A parent's open sub-issues are its dependencies.

Once its sub-issues are closed, a parent with a work type runs as a normal task: an integration or verification pass,
with its own acceptance criteria and `complexity:*`. A parent without one is closed without a run.

`type:epic` is for people; fact ignores it. Give it to every parent that holds a plan, and always to a parent of epics.
A parent with work of its own carries `type:epic` and its work type; a parent with no work carries `type:epic` alone and
no `complexity:*`.

## Dependencies

**Depend only on what is truly needed.** A dependency serializes runs, so add one only when an issue cannot be done
before the other has merged: it builds on code, an interface or a migration the other adds, or its tests could not pass
without it.

Touching the same files or area, a natural reading order, or "it would be tidier after" are not dependencies. Those
issues run in parallel, and each run merges its base and resolves the conflicts itself. To keep conflicts rare, split
work along file and package boundaries rather than ordering it.

Keep the dependency graph wide and shallow, so most issues are ready at once. Give the first issue of the longest chain
`priority:high`, so the chain starts first.

An issue likely to wait on a person (an open design question, a review, a human task, a risky change) holds everything
that depends on it. Nothing depends on it unless it truly must; split out the part that does not need its outcome.

Link leaves with GitHub's blocked-by links. If you cannot add them, write a `Depends on #3, #4` line in the body. An
issue runs only once everything it depends on is closed as completed.

Never add a blocked-by link from a parent to its own sub-issues: being a sub-issue already makes it one.

A blocker on a parent holds every issue under it. To make a whole plan wait on other work, block its parent rather than
each leaf.

## Ideas

An idea not ready to plan is an open issue labeled `fact:idea`, with no other `fact:*` label. The mirror keeps it and
the Tasks tab lists it; the scheduler does not start it. Planning it turns it into planned tasks; marking it ready makes
it a ready task as it is.

## Commands

Write a body to a file in the scratchpad and pass it with `--body-file`.

| Do | Command |
| --- | --- |
| Create | `gh issue create --title "..." --body-file <file> --label fact:ready --label type:feature --label complexity:standard` |
| Create a human task | `gh issue create --title "..." --body-file <file> --label type:human --label fact:needs-human` |
| Read | `gh issue view <n> --json number,title,body,labels,comments,state,stateReason` |
| List | `gh issue list --state open --label <label> --json number,title,labels` |
| Comment | `gh issue comment <n> --body-file <file>` |
| Read the status, before any edit | `gh api graphql -f query='{repository(owner:"Kahncode",name:"fact"){issue(number:<n>){status{name}}}}'` |
| Change labels | `gh issue edit <n> --add-label ... --remove-label ...` |
| Create a sub-issue | `gh issue create --parent <parent> ...` |
| Make an issue a sub-issue | `gh issue edit <parent> --add-sub-issue <child>` |
| Close without doing it | `gh issue close <n> --reason "not planned" --comment "..."` |

A run's task key looks like `gh:Kahncode/fact#12`; the issue number is the part after `#`.

Close as completed only work that is really done: the factory closes its own issues when their PRs merge, and a
completed close satisfies dependencies.

### Blocked-by links

Create an issue that has a blocker `fact:planned`, add the link, then set it `fact:ready`: created ready, it can start
before the link exists.

The link takes the blocker's database id, not its `#number`:

```
gh api repos/Kahncode/fact/issues/<blocker> --jq .id
gh api --method POST repos/Kahncode/fact/issues/<n>/dependencies/blocked_by -F issue_id=<database id>
```

### Setting the status

`gh` has no status flag, so use GraphQL. List the status ids (Backlog is `IS_kgAC`, Todo `IS_kgAD`):

```
gh api graphql -f query='{repository(owner:"Kahncode",name:"fact"){planningStatuses(first:20){nodes{id name}}}}'
```

Read an issue's own with `issue(number:<n>){id status{id name}}` in the same query. Set it with the issue's node id:

```
gh api graphql -f query='mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s}){issue{status{name}}}}' -f i=<issue node id> -f s=<status id>
```
