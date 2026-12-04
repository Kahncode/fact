---
name: land-ui-session
description: End a /ui-session: write its tests and docs, run the web checks in full, then land it like /land.
scope: project
disable-model-invocation: true
argument-hint: "[optional PR title]"
---

# Land a UI session

A `/ui-session` committed many small UI changes with no tests. This lands the whole session: tests and docs first,
then every web check, then the PR. The user typing `/land-ui-session` is the authorization to push and merge.

Work in the session's checkout (the default checkout: the first `worktree` line of `git worktree list --porcelain`),
with `git -C <checkout>` and absolute paths.

## 1. Read the whole change

`git -C <checkout> log --oneline main..HEAD` and `git -C <checkout> diff main...HEAD --stat`, then the diff itself.
Uncommitted changes: ask whether they belong to the session.

Done when: you can list every component, page and token the session changed.

## 2. Tests

Write and update the tests the whole change needs, by the `testing` skill: component tests beside the components,
the `web/e2e/` scenarios whose expectations the change moved, and `web/e2e/themes.spec.ts` for a new page.

Done when: every changed behaviour on that list is covered or, by the `testing` skill, deliberately left out.

## 3. Docs

Bring `docs/web/design/DESIGN.md` and `web/design/index.html` up to date with every new component, variant or page
behaviour (AGENTS.md, UI follows the design system), and `docs/spec/11-ui-and-notifications.md` where the change
made it wrong.

## 4. Check in full

In `web/`: `pnpm lint`, `pnpm typecheck`, `pnpm test` and `pnpm e2e` (first `pnpm exec playwright install --only-shell
chromium` if the browser is missing). A token change also runs `uv run python scripts/site_tokens.py`, and any Python
touched gets `land`'s Python checks. Fix in the code until all pass.

## 5. Land

Read `.agents/skills/land/SKILL.md` and follow it from its step 3 (Commit) to the end: commit the tests and docs,
push, open the PR, watch CI, merge. Title the PR for the whole session (the argument, if given): the squash keeps
only the PR title, not the session's commit subjects.
