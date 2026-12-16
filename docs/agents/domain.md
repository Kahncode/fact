# Domain docs

How the engineering skills consume fact's domain documentation. fact is single-context but does not use the stock `GLOSSARY.md` + `docs/adr/` layout; it uses the files below. Don't create `GLOSSARY.md` or `docs/adr/`.

## Before exploring, read these

- **Glossary**: `docs/spec/05-domain-model.md` (the **Terms** paragraph and the entity table). Label and task-source terms are in `docs/spec/12-integrations.md`.
- **Design decisions** (the ADR log for design): `docs/spec/16-decisions.md`.
- **Implementation decisions**: `docs/decisions/`, one file per decision (`docs/decisions/<yyyy-mm>/<dd>-<hhmm>-<slug>.md`, with **What:** and **Why:**; format in `docs/decisions/README.md`); search it, don't read it all. Earlier ones are in the read-only logs `docs/decisions.md`, `docs/decisions-2.md` and `docs/decisions-3.md`.
- **Spec index**: `docs/spec/README.md`; read only the sections your work touches.
- **Web UI design system**: `docs/web/design/DESIGN.md` whenever the work designs, plans or changes anything the web app shows (tokens in both themes, type, spacing, one component per meaning); `web/design/index.html` renders it.
- **Naming**: `docs/agents/naming.md` before naming anything (no vague classifier word, never a bare `type`; the table lists every rename).
- **Brand and voice**: `docs/brand/voice.md` when the work decides text humans read (the landing page, public docs, UI copy, notifications, fact[bot]'s fixed comments); the brandbook behind it is `docs/brand/modules/90_SYNTHESIS.md`.

## Writing

`docs/spec/` is the design. Planning (`/kahnclaude:plan`, `/kahnclaude:grill`, `/domain-modeling`) keeps it current as each decision is made, not at the end:

- A new or sharpened domain term goes into `docs/spec/05-domain-model.md` (the Terms paragraph or the entity table).
- A design decision goes into `docs/spec/16-decisions.md` (the Decided table or the "Also decided" list; move items out of "Still open" once resolved), with the details in the section it changes.
- A brand or copy decision (a tagline, a voice rule, an approved line, who the audience is) goes into `docs/brand/`: the module it belongs to, then `docs/brand/modules/90_SYNTHESIS.md` and, when it changes how fact writes, `docs/brand/voice.md` (`docs/brand/README.md`). A spec section names the copy a feature needs; the wording rules stay in `voice.md`.
- A change to how the web app looks (a token, a component, a variant, a rule) goes into `docs/web/design/DESIGN.md` and `web/design/`: `tokens.json`, and `index.html` in the same change (`uv run python scripts/design_system.py` regenerates the token block of `index.html` and of `web/src/styles/index.css` from `tokens.json`; `--check` verifies both). A token change also needs `uv run python scripts/site_tokens.py` in the same change (CI's `site` job runs its `--check` on any change to `web/design/tokens.json`). The site's own flair goes into `site/DESIGN.md`.
- Every other design change goes into the `docs/spec/` section it affects (`docs/spec/README.md` lists them). The spec describes the target application; don't mark what is not built yet (older sections still carry "today" notes; leave them).

**Planning goes straight to `main`, from a worktree of its own.** There is no shared planning worktree and no `planning` branch: planning sessions run at the same time, and a shared worktree has them rebase and commit each other's work. At the start of a session, `git fetch origin` and add a temporary worktree detached at the latest `main` under the checkout's `.claude/worktrees/` (git-ignored, where Claude Code keeps its own worktrees): `git worktree add --detach .claude/worktrees/plan-<topic> origin/main`. Write the session's spec changes there and nowhere else. To publish, commit, `git fetch origin`, `git rebase origin/main` (never merge: these are docs) and `git push origin HEAD:main`; if the push is rejected, fetch, rebase and push again. CI skips docs-only pushes to `main`. Push before creating the tasks that rely on the spec, so no run starts without it. A planning worktree is disposable: once its changes are pushed to `main` (and, when the session creates tasks, once they exist), remove it yourself with `git worktree remove .claude/worktrees/plan-<topic>` without asking the person, and delete its temporary files; never ask for permission to discard it. Only a worktree with commits not on `origin/main` or uncommitted changes is kept, and said so. Never touch another session's worktree.

Implementation decisions are not planning output: `docs/decisions/` (and the older logs `docs/decisions.md`, `docs/decisions-2.md` and `docs/decisions-3.md`, now read-only) records why the code was built the way it was, and only implementers write it. A new decision is a new file there, in the format of `docs/decisions/README.md`; never edit or delete another decision's file. Grilling never writes there.

## Use the glossary's vocabulary

When your output names a domain concept (task title, refactor proposal, test name), use the term as `05-domain-model.md` defines it: project vs repository, run, step, workspace, change set, harness. If a concept isn't there, either you're inventing language (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag decision conflicts

If your output contradicts an entry in `16-decisions.md` or the `docs/decisions*.md` files, say so explicitly rather than silently overriding:

> _Contradicts "Auto-merge: none in v0" (16-decisions.md), but worth reopening because…_
