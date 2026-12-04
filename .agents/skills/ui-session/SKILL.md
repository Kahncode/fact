---
name: ui-session
description: Interactive UI iteration in the default checkout: make each requested change, commit it, no tests until /land.
scope: project
disable-model-invocation: true
argument-hint: "[first change, or the area of the UI]"
---

# UI session

A fast loop with a person watching the web UI live. Vite hot-reloads from the **default checkout**, so every edit
goes there and nowhere else. Each request is one change or a batch of changes: make it, commit it, report it. Tests,
lint and docs wait for `/land-ui-session`.

This skill is the user's standing authorization to commit to the session's local branch after every request. It does
not authorize a push; `/land-ui-session` does.

## Start

1. Find the default checkout: the first `worktree` line of `git worktree list --porcelain`. Work there with absolute
   paths and `git -C <checkout>` for the whole session, even when the session started in another worktree.
2. `git -C <checkout> status --short` and `branch --show-current`:
   - Uncommitted changes: ask whether they belong to this session before touching anything.
   - On `main`: `git -C <checkout> checkout -b feat/ui-<topic>`, the topic from the argument or the first request.
   - On another branch: ask whether to continue on it or branch from `main`.
3. Read `docs/web/design/DESIGN.md` once. Every change uses its tokens and components.
4. Ask the user to confirm the UI is up (`fact dev` or `pnpm dev` in `web/` of that checkout). Never start, stop or
   restart a `fact dev` yourself: the running factory is not yours to touch.

Done when: the branch is checked out in the default checkout and the user sees the UI.

## Each request

1. **Read the feedback.** When it is ambiguous (which element, which state, how much), grill the user until it is
   clear, offering your likeliest reading. A clear request gets no question.
2. **Change it**, in the default checkout. Keep the change to what was asked. A token change goes in
   `web/design/tokens.json` and runs `uv run python scripts/design_system.py`, which regenerates the CSS Vite serves.
3. **Commit at once**: stage the changed files by name, one Conventional Commit (`feat(web): ...`, a one-line subject,
   the attribution trailer). A pre-commit hook failure gets fixed and committed again, never skipped.
4. **Report** in one or two lines: what changed, where to look, the short SHA.

Speed is the point: no tests, lint, typecheck or build between requests. The only checks are the ones the user sees: a
Vite error overlay or a console error they report is fixed in the next commit.

The session ends when the user types `/land-ui-session`.
