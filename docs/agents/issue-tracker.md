# Issue tracker: GitHub Issues on `Kahncode/fact`

fact's own work is planned as GitHub issues on `Kahncode/fact` (`.fact/project.yaml` has `task_source: {type: github}`). The factory's scheduler starts open issues labeled `fact:ready`, so the body and labels you write are what a run reads. Use the `gh` CLI for every operation; it infers the repo from `git remote -v`.

## Writing an issue (a ticket)

- **The spec lives in the issue body**, as the latest plan (`docs/spec/16-decisions.md`, "Where specs live"). Keep it current by editing the body, not by adding comments.
- **Body sections**, in this order: `## Goal`, `## Read first` (exact files and spec sections), `## Do`, `## Out of scope`, `## Acceptance criteria`. The factory reads the acceptance criteria from the `- [ ]` checklist under the `Acceptance criteria` heading, so every item must be checkable: an observable behavior a reviewer can confirm by a test, a `file:line` or a command. Which criteria get a test is the testing rules' call (`docs/guides/testing.md`), not the issue's.
- **Approved mockups** (`docs/mockups/`): when a design was approved as an HTML mockup, the issue has an `## Approved mockup` section after `## Do`: the file, the elements by their `data-approved` attribute (or selector), and, for each, the literal HTML (a fenced block, trimmed to what the task builds) or the exact path and line range. The task reproduces the markup, classes, styles and approved copy, translated into the project's components; a difference needs a reason in the PR. Never replace the HTML with a description of it: the description would be built differently. An element the mockup does not mark approved is a sketch. A mockup is temporary: the epic's last task deletes it once everything it shows is built (`docs/mockups/README.md`), so write that task whenever you plan work from one.
- **Labels**: one `fact:*` (below), one work type (`type:feature`, `bug`, `chore` or `incident`) and one `complexity:*` (`trivial`, `standard`, `complex`) for anything that runs; `type:epic` on parents (below); optionally one `priority:*` (`urgent`, `high`, `medium`, `low`; none means `medium`), which orders the scheduler's starts within the project and raises the issues it waits on. See `docs/agents/triage-labels.md`.
- **`fact:ready` or `fact:planned`** (until the M5 planner): a leaf issue, standalone or a sub-issue, is created `fact:ready`; a parent issue (one with sub-issues, only once the person asked for it: see below) is created `fact:planned` unless they said `fact:ready`. The person approves a plan by setting its parent `fact:ready`; a sub-issue runs only once every ancestor is ready (`docs/spec/08-planning.md`, Parent issues and sub-issues). Create issues only after the person confirmed the breakdown in the conversation. Never set a parent `fact:ready` yourself.
- **Status follows the `fact:*` label you set**: Backlog with `fact:planned`, Todo with `fact:ready` (see Commands). Set it when you create the issue and whenever you change its `fact:*` label, and only from Backlog, Todo or no status: never move one back or touch In progress, In review, Done, Not planned or Duplicate. Runs move it further (`docs/spec/12-integrations.md`, Issue status).
- **`fact:needs-human` and `fact:running`**: the factory sets `fact:needs-human` and only a person clears it; you add it yourself only to an issue that a person must do, when the person you work with agreed so (it holds the issue, keeping `fact:ready`), and never remove it; `fact:running` is retired: fact never writes it, and a person may delete it from the repository.
- **Do trivial work now, don't file it**: a run costs about 30 minutes; a person in an interactive session does a near-trivial change (a few files, obvious tests, no design question) in minutes. When planning turns up such a change and the session can work in a clean worktree, make it there on its own branch and open its PR, instead of creating an issue. An issue already created for it is taken off `fact:ready` first, with a comment, so no run starts it.
- **Sizing a leaf issue: by the agent's effort, not by concern.** The scarce thing is agent time and context, not the number of PRs. Every task costs a run (about 30 minutes for a `standard` one, an hour or two for a `complex` one) plus CI, and a task waits for its blockers, so each extra task adds queueing, re-reading of the same context and a merge to resolve. Plan in as few tasks as the work allows, as parallel as it allows, and no larger than one agent can hold.
  - `trivial`: minutes, a few files. `standard`: one concern, about 30 minutes. `complex`: one coherent area built end to end (a feature with its backend, UI and tests; a page and its components), an hour or two. Prefer one `complex` task to a chain of `standard` ones when the parts share context.
  - **Pack** what shares context: the same spec sections, package or components, the same approved mockup, parts where a later one builds on an earlier one's code (a chain would serialize the runs and re-read the same context). Never split only for a cleaner history or "one concern per PR".
  - **Split** when the parts are independent and each is worth at least a `standard` run, so they run in parallel; when they need different context (different packages or technologies, different spec sections); when one part waits on a person, an account or a risky decision, which keeps it off the critical path; when a small foundation others need at once (a scaffold) should go first and fast so the rest can start; or when the task passes the context budget below.
  - **Context budget** (signs a task is too large for one agent): `## Read first` of more than about eight files or sections, more than two unrelated packages or three spec sections, or more than about twelve acceptance criteria.
  - **A big task is ordered**: `## Do` is numbered steps in build order, the stable foundation first, each leaving the repository green, so each step's checkpoint pushes and a stopped or confused run loses nothing and the next run continues from the branch. An approved design goes in as the material itself (an approved mockup's HTML), never as a description.
  - **Review**: one PR a person can review in one sitting by following its steps; a diff that is mostly mechanical or generated (a scaffold, components built from an approved mockup) may be larger.
  - It ends green (lint, format, tests, CI) with its tests in the same PR, and can be done from its own body, `AGENTS.md` and `## Read first`.
  - Count the longest chain in runs, not tasks: aim for at most three runs in sequence. A chain of small tasks is a sign to pack them into one.
- **Always ask before creating an epic or any parent issue, and say how it goes out.** No epic is the default: independent or chained work is standalone leaf issues with blocked-by links, and a parent is never made only to group them. Before creating a parent (an epic or any issue with sub-issues), ask the person whether it is wanted at all, and whether it goes out `fact:planned` (they approve the plan later) or `fact:ready`; leaf issues the person approved in the conversation are created `fact:ready`. Never create a parent on your own judgment.
- **Parents**: work bigger than one leaf becomes a parent issue with sub-issues. A parent's open sub-issues are its dependencies. Once they are closed, a parent with a work type runs as a normal task (an integration or verification pass, with its own acceptance criteria and `complexity:*`); a parent without one is closed without a run.
- **Epics**: `type:epic` is for people; fact ignores it. Give it to every parent that holds a plan, and always to a parent of epics. A parent with work of its own carries `type:epic` and its work type; a parent with no work carries `type:epic` alone and no `complexity:*`.
- **Depend only on what is truly needed**: a dependency serializes runs, so add one only when an issue cannot be done before the other has merged: it builds on code, an interface or a migration the other adds, or its tests could not pass without it. Touching the same files or area, a natural reading order, or "it would be tidier after" are not dependencies: those issues run in parallel, and each run merges its base and resolves the conflicts itself. To keep conflicts rare, split work along file and package boundaries rather than ordering it.
- **Plan for the scheduler**: keep the dependency graph wide and shallow so most issues are ready at once. An issue likely to wait on a person (an open design question, a review, a human action, a risky change) holds everything that depends on it, so nothing depends on it unless it truly must; split out the part that does not need its outcome so that part runs meanwhile. Give the first issue of the longest chain `priority:high` so the chain starts first.
- **Dependencies between leaves**: GitHub blocked-by links. If you can't add them, write a `Depends on #3, #4` line in the body. An issue runs only once everything it depends on is closed as completed. Don't add blocked-by links from a parent to its own sub-issues: being a sub-issue already makes it one. A blocker on a parent holds every issue under it, so to make a whole plan wait on other work, block its parent rather than each leaf.

## Commands

- **Create**: `gh issue create --title "..." --body-file <file> --label fact:planned --label type:feature --label complexity:standard`. Write the body to a file in the scratchpad and pass it with `--body-file`.
- **Read**: `gh issue view <n> --json number,title,body,labels,comments,state,stateReason`.
- **List**: `gh issue list --state open --label <label> --json number,title,labels`.
- **Sub-issue**: `gh issue create --parent <parent> ...`, or `gh issue edit <parent> --add-sub-issue <child>`.
- **Blocked-by**: `gh api --method POST repos/Kahncode/fact/issues/<n>/dependencies/blocked_by -F issue_id=<blocker database id>`. Get the database id with `gh api repos/Kahncode/fact/issues/<blocker> --jq .id` (not the `#number`).
- **Status**: `gh` has no status flag yet; use GraphQL. Status ids: `gh api graphql -f query='{repository(owner:"Kahncode",name:"fact"){planningStatuses(first:20){nodes{id name}}}}'` (today Backlog `IS_kgAC`, Todo `IS_kgAD`), or read them from an issue (`issue(number:<n>){id status{id name}}`). Set: `gh api graphql -f query='mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s}){issue{status{name}}}}' -f i=<issue node id> -f s=<status id>`.
- **Comment**: `gh issue comment <n> --body-file <file>`.
- **Labels**: `gh issue edit <n> --add-label ... --remove-label ...`.
- **Close**: `gh issue close <n> --reason "not planned" --comment "..."`. Close as completed only for work that is really done: the factory closes its own issues when their PRs merge, and a completed close satisfies dependencies.

## Overrides for the kahnclaude skills

Plan with `/kahnclaude:plan` (its grilling is `/kahnclaude:grill`). Its `references/issues.md` is a generic form of this file; where they differ, this file and `docs/agents/domain.md` win. fact's docs are not laid out as the skills expect:

| The skill says | In fact |
| --- | --- |
| `docs/spec/<area>.md`, the reason beside the design | the `docs/spec/` section it affects (`docs/spec/README.md`); the decision and its reason in `docs/spec/16-decisions.md` |
| "Still open" in the page | "Still open" in `docs/spec/16-decisions.md` |
| `docs/spec/glossary.md` | `docs/spec/05-domain-model.md` |
| `docs/spec/backlog.md` | `docs/spec/999-backlog.md` (`/next-in-backlog` surveys it) |
| `docs/spec/mockups/<name>/` | `docs/mockups/<name>/` (`docs/mockups/README.md`) |
| `docs/design/` | `docs/web/design/DESIGN.md` for the web app, `site/DESIGN.md` for the site |
| `docs/as-built/` | `docs/ARCHITECTURE.md` and the package READMEs |
| `docs/adr/` | `docs/spec/16-decisions.md` for design decisions, `docs/decisions/` for implementation ones |

## Overrides for the mattpocock skills

Where a skill's instructions differ from this file, this file wins.

- **`/grill-with-docs`**: write decisions into `docs/spec/` as they are made (`docs/agents/domain.md`), never into `GLOSSARY.md`, `docs/adr/` or `docs/decisions*.md`. Push the spec changes to `main` (`docs/agents/domain.md`, Planning goes straight to `main`) before creating any issue, so `## Read first` points at sections that exist and no run starts without them.
- **`/to-spec`**: after asking the person (a parent is never made unasked), publish one parent issue labeled `fact:planned` (or `fact:ready` when they said so; ignore the skill's `ready-for-agent`), and `type:epic`; if the parent has work of its own after its sub-issues, also give it its work type, a `complexity:*` and `## Acceptance criteria`. Point at the `docs/spec/` sections it relies on. Skip `/to-spec` for work that fits in one leaf issue.
- **`/to-tickets`**: pass the parent issue number; every ticket becomes its sub-issue. Write each ticket with this file's body sections (`## Goal`, `## Read first`, `## Do`, `## Out of scope`, `## Acceptance criteria`), not the skill's template, and do list exact files and spec sections in `## Read first`. Label each ticket `fact:ready` plus its `type:*` and `complexity:*` (and `priority:*` when it should not be `medium`), and add blocked-by links between tickets in dependency order.
- **`/implement` and `/implement-spec`**: not used for fact's own issues; the factory runs them.

## Pull requests as a triage surface

**PRs as a request surface: no.** PRs are opened by the factory (`fact[bot]`) or by you.

## When a skill says "publish to the issue tracker"

Create a GitHub issue as described in **Writing an issue**.

## When a skill says "fetch the relevant ticket"

`gh issue view <n> --json number,title,body,labels,comments`. Run keys look like `gh:Kahncode/fact#12`; the number is the part after `#`.

## Ideas not ready to plan

Open an issue labeled `fact:idea` (mirrored, never ready, so the scheduler never starts it).

## Wayfinding operations

Used by `/wayfinder`. The **map** is one issue and each **child** is a sub-issue. Wayfinding issues never get `fact:*` labels, so the scheduler never runs them. The `wayfinder:*` labels are the only ones you may create by hand (`gh label create wayfinder:map`, and so on), the first time you need them.

- **Map**: an issue labeled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body.
- **Child ticket**: a sub-issue of the map, labeled `wayfinder:<type>` (`research`, `prototype`, `grilling` or `task`). Once claimed, it is assigned to the person driving.
- **Blocking**: blocked-by links (see **Commands**), or a `Blocked by: #<n>, #<n>` line where links aren't available. A ticket is unblocked when every blocker is closed.
- **Frontier**: the map's open sub-issues with no open blocker and no assignee. The first in map order wins.
- **Claim**: `gh issue edit <n> --add-assignee @me`, before any other write.
- **Resolve**: comment the answer, close the issue, then add a gist and link to the map's Decisions-so-far. An outcome that becomes real work becomes a normal planned issue.
