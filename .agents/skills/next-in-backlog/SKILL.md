---
name: next-in-backlog
description: Survey the backlog, open ideas and planned-but-not-ready issues on Kahncode/fact, choose with the user what to plan next, then run plan-tasks on it.
scope: project
disable-model-invocation: true
argument-hint: "[optional theme to narrow the survey]"
---

# Next in backlog

Find what to plan next and plan it. The survey is read-only; nothing is filed, labeled or edited until the user has
chosen, and then `plan-tasks` does the planning.

If the user gave a theme, narrow every step to it.

## 1. Gather

Read these together:

- `docs/spec/999-backlog.md`, whole: the road to 1.0 is the gate, then Now, Next, Later. Note every item marked
  `no issue`, `unverified` or `needs you`.
- Open ideas:
  `gh issue list -R Kahncode/fact --label fact:idea --state open --limit 200 --json number,title,labels,createdAt`
- Planned, not ready:
  `gh issue list -R Kahncode/fact --label fact:planned --state open --limit 200 --json number,title,labels,createdAt`
- Untriaged: open issues with no `fact:*` label (the same list without `--label`, filtered to those with no label
  starting `fact:`).
- Every issue number the backlog links, with its state
  (`gh issue list -R Kahncode/fact --state all --limit 1000 --json number,state,stateReason`), to find stale links.

Read an issue's body (`gh issue view <n> --json body,comments`) only when its title is not enough to place it.

Done when: you hold the backlog's unfiled items, every idea, every planned issue and every untriaged issue.

## 2. Sort

Group everything by theme, using the backlog's own headings (Operate the hosted factory, Reasonable security, Committed
SDK and API, Reliability, Runners, Site, Agent quality, Insights, ...). Within each theme, rank:

1. Road to 1.0 items, blockers first (the backlog names them, such as #273 and project isolation).
2. Items with no issue at all: nothing can run until they are planned.
3. `fact:idea` issues.
4. `fact:planned` issues that look ready to mark `fact:ready` with no more design: list them apart as a batch the user
   may promote, rather than plan again.

Note separately, without acting: stale backlog links (closed issues still listed, a duplicate's replacement), untriaged
issues, `unverified` items, and items only a person can do (`needs you`).

## 3. Choose together

Present, in the conversation:

- A short menu: per theme at most three candidates, each one line (`#n title` or the backlog item, why it matters now,
  rough size). Lead with your recommendation and say why.
- The promote batch, the stale links and the untriaged issues, one line each.

Then ask with `AskUserQuestion`: which item or theme to plan (your recommendation first, marked Recommended), and
whether to fix stale links or promote the batch first. Ask follow-ups until one item or one theme is chosen. Several
backlog items that belong together (one theme) can be one planning session.

Done when: the user named one item or theme to plan, and said yes or no to each side action.

## 4. Side actions, if chosen

Only what the user approved:

- Stale links: fix `docs/spec/999-backlog.md` as `docs/agents/domain.md` says (its own worktree at `origin/main`,
  `docs(spec): ...` commit, rebase, push to `main`), and update its "Last checked" date.
- Promote: `gh issue edit <n> -R Kahncode/fact --remove-label fact:planned --add-label fact:ready` and set the status to
  Todo (`docs/agents/issue-tracker.md`, Commands).
- Triage: label as `docs/agents/triage-labels.md` says.

## 5. Plan

Run the `plan-tasks` skill on the choice: call the Skill tool with `plan-tasks` and the issue number or theme as its
argument. If the tool refuses (it is user-invoked only), read `.agents/skills/plan-tasks/SKILL.md` and follow it with
that argument. Pass along what the survey found: the backlog lines and related issues for the theme, so the grilling
starts from them.

Once `plan-tasks` has created the issues, and before it removes its worktree, edit the chosen item's line in
`docs/spec/999-backlog.md` to link them (replacing `no issue`), commit (`docs(spec): link <topic> in the backlog`),
rebase and push to `main` the same way.

Report: what was chosen, the side actions done, then `plan-tasks`' own report.
