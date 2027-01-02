# Planning

Where a planning session writes what it decides, and how it publishes. Planning is `/kahnclaude:plan` or
`/kahnclaude:grill` in Claude Code, or a planning session in fact's UI ([Planning
sessions](../spec/planning-sessions.md)). The tasks it files follow [Writing issues](issues.md).

## Where to write

`docs/spec/` is the design. Keep it current as each decision is made, not at the end.

| What was decided | Where it goes |
| --- | --- |
| A design change | The [spec](../spec/README.md) page of its area, the reason in a short paragraph beside the design |
| A new or sharpened domain term | [`docs/spec/glossary.md`](../spec/glossary.md) |
| Work not planned yet | [`docs/spec/backlog.md`](../spec/backlog.md) (`/kahnclaude:next-in-backlog` surveys it), or a `fact:idea` issue |
| An open question | "Still open" in the spec page it belongs to |
| A step only a person can take | A [human task](issues.md#work-only-a-person-can-do), filed with the plan's other issues |
| A decision that meets the bar below | An ADR in `docs/adr/`, linked in one line from the page it explains |
| A brand or copy decision | `docs/brand/` (below) |
| How the web app looks | `docs/design/` and `web/design/` (below) |
| The site's own look | `site/DESIGN.md` |
| A screen or state of the web app, approved | The [master mockup](../design/mockups.md), `web/design/mockups.html` ([Approved mockups](issues.md#approved-mockups)) |
| A page of the site, approved | `docs/spec/mockups/<name>/index.html` ([Approved mockups](issues.md#approved-mockups)) |

The spec describes the target application. Never mark in it what is built or not built yet.

When a design changes, rewrite its reason; git keeps the old one. Never append a list of decisions to a page.

Why code was built the way it was is not planning output. It goes beside what it explains in a page of
[`docs/as-built/`](../as-built/README.md), and the implementer writes it, never a planning session.

### ADRs

Write an ADR only for a decision that is hard to reverse, surprising without context and the result of a real trade-off:
one short file, `docs/adr/YYYY-MM-DD-slug.md`, written with `/kahnclaude:adr`. Any other reason stays beside the design.

Never rewrite an ADR: a new one supersedes it.

### Brand and copy

A tagline, a voice rule, an approved line or who the audience is goes into the module of `docs/brand/modules/` it
belongs to, then `docs/brand/modules/90_SYNTHESIS.md` and, when it changes how fact writes,
[`docs/brand/voice.md`](../brand/voice.md). The process is in [`docs/brand/README.md`](../brand/README.md).

A spec page names the copy a feature needs; the wording rules stay in `voice.md`.

### Web design

A token, component, variant or rule goes into [`docs/design/`](../design/README.md) and `web/design/` in the same
change: `tokens.json` for a token, `css/` and `index.html` for a component or variant, the [master
mockup](../design/mockups.md) for a screen or a state. A design is drawn in the master mockup, at desktop and phone
width, and the person approves it there before any task is filed.

After a token change, run both generators in the same change (`--check` verifies each):

- `uv run python scripts/design_system.py` writes `web/design/css/tokens.css` and the token block of
  `web/src/styles/index.css`;
- `uv run python scripts/site_tokens.py` writes the site's `site/src/styles/tokens.css`. CI's `site` job checks it on
  any change to `web/design/tokens.json`.

## Planning goes straight to `main`

Planning changes docs only, so it goes to `main` without a PR, from a worktree of its own. There is no shared planning
worktree and no `planning` branch: sessions run at the same time, and in a shared worktree they rebase and commit each
other's work.

1. At the start, add a temporary worktree detached at the latest `main`, under the checkout's git-ignored
   `.claude/worktrees/`:

   ```
   git fetch origin
   git worktree add --detach .claude/worktrees/plan-<topic> origin/main
   ```

2. Write the session's spec changes there and nowhere else. A change to the [master mockup](../design/mockups.md) runs
   its check first, in `web/`: `pnpm install --frozen-lockfile`, then `pnpm exec vitest run src/mockups.test.ts`, as a
   push to `main` runs CI's `web` job.
3. Check the Markdown before pushing, as a planning push skips CI. A line holds at most 120 characters (a table row
   600), a file at most 36,000; `--fix` breaks the long lines, and a file over its size is yours to cut or split:

   ```
   uv run python scripts/markdown_lengths.py --changed-since origin/main --fix
   ```

4. Commit, then publish. Rebase, never merge: these are docs.

   ```
   git fetch origin
   git rebase origin/main
   git push origin HEAD:main
   ```

   If the push is rejected, fetch, rebase and push again. Never force-push. CI skips docs-only pushes to `main`.
5. Create the tasks only after the push, so no run starts without the spec it relies on.
6. Once the changes are on `main` (and the tasks, if any, exist), remove the worktree yourself with `git worktree remove
   .claude/worktrees/plan-<topic>` and delete its temporary files.

Never ask for permission to discard a planning worktree: it is disposable. Keep one only when it has commits not on
`origin/main` or uncommitted changes, and say so.

Never touch another session's worktree.

## Use the glossary's vocabulary

When you name a domain concept (a task title, a refactor proposal, a test name), use the term as the
[glossary](../spec/glossary.md) defines it: project or repository, run, step, workspace, change set, harness.

A concept that is not there means one of two things: you are inventing language, so reconsider, or there is a real gap,
so add the term. [Naming](naming.md) has the rules for new names.

## Flag conflicts

Before changing an area, read the ADRs and the spec pages that cover it. If what you propose contradicts one, say so
instead of silently overriding it:

> _Contradicts "Runs never move to another version" (`docs/adr/2026-11-29-runs-never-move-to-another-version.md`), but
> worth reopening because…_
