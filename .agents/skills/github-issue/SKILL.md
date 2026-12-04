---
name: github-issue
description: Do one of fact's GitHub issues by hand in this session, instead of the factory, then land it with /land.
scope: project
disable-model-invocation: true
argument-hint: <issue number or URL>
---

# Do an issue by hand

The factory runs fact's issues; this is for the ones a person takes over: a `fact:needs-human` task, a run that went
wrong, near-trivial work. AGENTS.md and `docs/agents/issue-tracker.md` hold the rules; this is only the sequence.

1. **Read it**: `gh issue view <n> --json number,title,body,labels,comments,state`, then its `## Read first`.
2. **Take it off the factory**, so no run starts it while you work: if it carries `fact:ready`, remove the label with
   a comment saying it is being done by hand. If a run of it is going (its page in the UI, or the factory's context
   section in the body), ask the user to stop it first and wait. Leave its status and `fact:needs-human` alone.
3. **Worktree**: `git fetch origin`, then `git worktree add -b <feat|fix>/<slug> .claude/worktrees/gh-<n> origin/main`.
   A run's branch `fact/<safe key>` with work worth keeping: ask whether to continue on it instead.
4. **Build it** there by AGENTS.md. A `complex` issue gets a plan the user approves before code; the rest go
   straight to work. Tests by the `testing` skill.

Done when: every `## Acceptance criteria` item holds, checked one by one. Then tell the user it is ready for `/land`,
whose PR body carries `Fixes #<n>` so the merge closes the issue.
