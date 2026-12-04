---
name: plan-tasks
description: Grill a plan with docs, push the agreed spec straight to main, then file its tasks as GitHub issues on Kahncode/fact.
scope: project
disable-model-invocation: true
argument-hint: "[idea, problem, or issue number]"
---

# Plan tasks

A planning session from an idea to issues the factory can run. Two references hold the rules; read both before step 1
and follow them over anything a called skill says:

- `docs/agents/domain.md`: where decisions go and how the spec reaches `main` (its own worktree, rebase, push).
- `docs/agents/issue-tracker.md`: how a task is written, sized, labeled, linked and created, and its overrides for the
  mattpocock skills.

The input is the user's argument: a raw idea, or an issue number (`gh issue view <n> --json
number,title,body,labels,comments`) to plan from, typically a `fact:idea`.

## 1. Worktree

`git fetch origin`, then `git worktree add --detach .claude/worktrees/plan-<topic> origin/main`. Every spec edit of the
session goes there, never in the checkout you started in.

Done when: the worktree exists at the latest `origin/main`.

## 2. Grill

Call the Skill tool for `mattpocock-skills:grilling` and `mattpocock-skills:domain-modeling` (together, what
`/grill-with-docs` runs), with `issue-tracker.md`'s `/grill-with-docs` override: each decision goes into `docs/spec/`
in the worktree as it is made (`domain.md`, Writing), never into `GLOSSARY.md`, `docs/adr/` or `docs/decisions*.md`.

- Read `docs/spec/README.md` and the sections the idea touches before the first question, so questions are about the
  design, not about what the spec already says.
- UI work: decide it on an HTML mockup in `docs/mockups/<name>/` (`docs/mockups/README.md`, the design system in
  `docs/web/design/DESIGN.md`), before and after, and mark what the user approves with `data-approved`.
- Flag any conflict with `docs/spec/16-decisions.md` as `domain.md` says.

Done when: the user says the design is agreed, every question this session raised is decided or listed under "Still
open" in `16-decisions.md`, and the spec in the worktree says all of it.

## 3. Breakdown

Propose the tasks in the conversation before writing any of them: per task its title, `type:*`, `complexity:*`,
optional `priority:*`, what it builds, its `## Read first`, and what it is blocked by. Size, pack and split by
`issue-tracker.md` (Sizing a leaf issue, Depend only on what is truly needed, Plan for the scheduler); show the longest
chain in runs.

- Trivial work (`issue-tracker.md`, Do trivial work now) is offered to be done in this session instead of filed.
- No parent by default. If the plan seems to need one, ask whether it is wanted and whether it goes out `fact:planned`
  or `fact:ready`.

Done when: the user confirmed the list, the dependencies and any parent.

## 4. Push the spec

In the worktree: commit (`docs(spec): ...`, attribution trailer), `git fetch origin`, `git rebase origin/main`,
`git push origin HEAD:main`; on a rejected push, fetch, rebase and push again.

Done when: `git log origin/main` has the spec commit. No issue is created before this.

## 5. Create the issues

For each task, write its body to a file in the scratchpad with `issue-tracker.md`'s sections (`## Goal`,
`## Read first`, `## Do`, `## Approved mockup` when one applies, with the literal HTML, `## Out of scope`,
`## Acceptance criteria`), then create it with its labels (Commands). Then, in this order:

1. sub-issues under the parent, if there is one;
2. blocked-by links in dependency order;
3. the status that matches each `fact:*` label (Backlog for `fact:planned`, Todo for `fact:ready`);
4. for an input issue that this plan replaces, edit or close it as the user decided in step 3.

Call `link_issue` for each issue created, when the tool exists.

Done when: every confirmed task exists with its labels, status and links, and each `## Read first` names files and
sections present on `main`.

## 6. Clean up

`git worktree remove .claude/worktrees/plan-<topic>` and delete the scratch body files, without asking. Keep the
worktree only if it holds work not on `origin/main`, and say so.

Report: the spec commit, then each issue as `#n title` with its URL, labels and blockers.
