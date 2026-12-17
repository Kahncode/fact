---
name: next-in-backlog
description: Survey the backlog, open ideas and planned-but-not-ready issues on Kahncode/fact, choose with the user what to plan next, then hand it to /kahnclaude:plan.
scope: project
disable-model-invocation: true
argument-hint: "[optional theme to narrow the survey]"
---

# Next in backlog

Find what to plan next and hand it over. The survey is read-only; nothing is filed, labeled or edited until the user has
chosen, and then `/kahnclaude:plan` does the planning.

If the user gave a theme, narrow every step to it.

## 1. Gather

Read these together:

- `docs/spec/backlog.md`, whole: the road to 1.0 is the gate, then Now, Next, Later. Note every item marked
  `no issue`, `unverified` or `needs you`.
- Open ideas:
  `gh issue list -R Kahncode/fact --label fact:idea --state open --limit 200 --json number,title,labels,createdAt`
- Planned, not ready:
  `gh issue list -R Kahncode/fact --label fact:planned --state open --limit 200 --json number,title,labels,createdAt`
- Human tasks, open steps only a person can take (`docs/guides/issues.md`, Work only a person can do):
  `gh issue list -R Kahncode/fact --label fact:needs-human --state open --limit 200 --json number,title,labels,createdAt`,
  those labeled `type:human`. The others are the factory's holds: leave them to the Inbox.
- Untriaged: open issues with no `fact:*` label (the same list without `--label`, filtered to those with no label
  starting `fact:`).
- Every issue number the backlog links, with its state
  (`gh issue list -R Kahncode/fact --state all --limit 1000 --json number,state,stateReason`), to find stale links.

Read an issue's body (`gh issue view <n> --json body,comments`) only when its title is not enough to place it.

Done when: you hold the backlog's unfiled items, every idea, every planned issue, every human task and every untriaged
issue.

## 2. Sort

Group everything by theme, using the backlog's own headings (Operate the hosted factory, Reasonable security, Committed
SDK and API, Reliability, Runners, Site, Agent quality, Insights, ...). Within each theme, rank:

1. Road to 1.0 items, blockers first (the backlog names them, such as #273 and project isolation).
2. Items with no issue at all: nothing can run until they are planned.
3. `fact:idea` issues.
4. `fact:planned` issues that look ready to mark `fact:ready` with no more design: list them apart as a batch the user
   may promote, rather than plan again.

Note separately, without acting: stale backlog links (closed issues still listed, a duplicate's replacement), untriaged
issues, `unverified` items, open human tasks (those blocking other work first), and backlog items only a person can do
(`needs you`) that have no human task yet.

## 3. Choose together

Present, in the conversation:

- A short menu: per theme at most three candidates, each one line (`#n title` or the backlog item, why it matters now,
  rough size). Lead with your recommendation and say why.
- The promote batch, the human tasks (filed, and missing), the stale links and the untriaged issues, one line each.

Then ask with `AskUserQuestion`: which item or theme to plan (your recommendation first, marked Recommended), and
whether to fix stale links, file the missing human tasks or promote the batch first. Ask follow-ups until one item
or one theme is chosen. Several backlog items that belong together (one theme) can be one planning session.

Done when: the user named one item or theme to plan, and said yes or no to each side action.

## 4. Side actions, if chosen

Only what the user approved, and never on an issue whose status is In progress or later: it is frozen
(`docs/guides/issues.md`, Never edit an issue a run has started).

- Stale links: fix `docs/spec/backlog.md` as `docs/guides/planning.md` says (its own worktree at `origin/main`,
  `docs(spec): ...` commit, rebase, push to `main`), and update its "Last checked" date.
- Promote: `gh issue edit <n> -R Kahncode/fact --remove-label fact:planned --add-label fact:ready` and set the status to
  Todo (`docs/guides/issues.md`, Commands). A run may start at once, so promote only an issue whose text is final.
- Human tasks: file each missing one as `docs/guides/issues.md` says, and link it from its backlog line.
- Triage: label as `docs/guides/issues.md` says.

## 5. Hand over

Planning is `/kahnclaude:plan`, which only the user can start. First say what the survey found for the choice: its
backlog lines and related issues, so the grilling starts from them. Then give the user the command to type in this same
session, `/kahnclaude:plan <issue number or theme>`, and remind them that `docs/guides/issues.md` wins
over the skill where they differ.

When that plan creates its issues in this session, link them on the chosen item's line in `docs/spec/backlog.md`
(replacing `no issue`) before its worktree is removed: commit (`docs(spec): link <topic> in the backlog`), rebase and
push to `main` the same way.

Report: what was chosen, the side actions done, and the command to run.
