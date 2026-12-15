---
name: land
description: Commit the local work, push it, open or update its PR, watch CI, fix what fails, and squash-merge the PR once it is green. Only when the user types /land.
scope: project
disable-model-invocation: true
argument-hint: [optional PR title or commit message]
---

# Land

Takes the local iteration all the way to `main`: commit, push, PR, CI, merge. The user typing `/land` is the
authorization to merge; nothing else is (the built-in `/ship` and `/steward` never merge, this one does).

## 1. Branch

- `git branch --show-current`. On `main`, create a branch first (`feat/`, `fix/`, `docs/`, `refactor/` + a short
  name from the change), carrying the working tree over.
- `gh pr view --json number,state,title,body,url` tells whether the branch already has a PR. A merged or closed one
  means this is new work: branch again from the current state.

## 2. Check locally

Be optimistic and cheap: run only what the change touches, and CI runs the rest (`lint`, `test`, `test-windows`,
`postgres`, `web`), so nothing is paid for twice. **Never run the full suite** (`uv run pytest` with no path, or every package's tests).
Look at `git status` and `git diff --stat`, then all of this must pass before committing:

- Python (`*.py`, `pyproject.toml`, `uv.lock`, `.fact/`): `uv run ruff check . --fix`, `uv run ruff format .` and
  `uv run lint-imports` (all quick), then `uv run pytest` on **only the test files relevant to the change**, named
  one by one: the tests of each module you changed or added (`worker/src/fact/worker/reporting.py` ->
  `worker/tests/test_reporting.py`), the tests you wrote or edited, and the ones that exercise the behaviour you
  changed (grep `worker/tests` etc. for the function or module name). Pass the files in one `uv run pytest <file>
  <file> ...` call, or a single test as `file::test_name`. A package's whole `tests/` folder only when the change is
  in its shared plumbing and no narrower selection is honest.
- `api/` routes or models: `uv run python scripts/openapi_snapshot.py`, then `pnpm gen:api` in `web/`.
- `fact.sdk` or the `.fact/project.yaml` schema: `uv run python scripts/sdk_snapshot.py` (the version must move).
- `web/`: in `web/`, `pnpm lint` and `pnpm typecheck` (quick), then `pnpm test <file> <file> ...` on only the
  component and test files you changed or that cover what you changed (`pnpm test src/routes/run.test.tsx`), never
  the whole `pnpm test`. Run `pnpm e2e` only when the user asks or the change is in `web/e2e/`; otherwise CI's `web`
  job runs it.

General rule: test what you changed, individually; CI runs everything else.

Fix failures in the code, never by loosening a rule. A failure that is not ours (already red on `main`) is reported,
not fixed silently.

## 3. Commit

- Stage the files of this iteration by name; never `.env`, tokens, `.claude/skills`, `.claude/agents`, scratch files.
  Ask when unsure whether a modified file belongs.
- One commit, or a few when the work holds clearly separate changes. Conventional Commits, scope from `git log`
  (`feat(web): ...`), never an issue id; end with the attribution trailer from the system reminder.
- A pre-commit hook failure: fix, re-stage, commit again (a new commit, never `--amend` of a pushed one).

## 4. Push and open the PR

- `git push -u origin HEAD`. Never force-push.
- No PR: `gh pr create --base main --title "<type(scope): subject>" --body-file <scratchpad file>`. The PR's
  title becomes the squash commit's subject, so it follows the same convention.
- PR exists: update its title and body (`gh pr edit`) when the new commits change what it says.
- Body, in the repository's style (see `gh pr view 251`): one or two sentences of what and why, a bullet per
  change (bold the area), how it was verified, and what is known and not fixed. Link the issue (`Fixes #n`) when
  there is one. End with the attribution line from the system reminder.

## 5. Watch CI

- `gh pr checks <n> --watch --interval 30` with `run_in_background: true`; you are notified when it exits.
  PRs gate on `check` (Linux), `postgres` and `web`.
- Failure: `gh run view <run id> --log-failed` (and `gh run download <run id> -n playwright-report` for e2e),
  fix it locally, check, commit, push, watch again. A flaky failure (passes locally, unrelated to the change) gets
  one `gh run rerun <run id> --failed`; a second failure is treated as real.
- Conflict or behind (`gh pr view <n> --json mergeable,mergeStateStatus`): `git fetch origin`,
  `git merge origin/main`, resolve, check, push. Merge, not rebase, so no force-push is needed.
- Stop and ask the user after three fix rounds on the same failure, or when a fix needs a decision (a design
  change, a breaking migration, an API compatibility break).

## 6. Merge

Once every required check is green on the PR's head:

```
gh pr merge <n> --squash --delete-branch --match-head-commit <head sha>
```

Then `git checkout main`, `git pull --ff-only`, and `git branch -D <branch>` if it is still there.

Report the PR URL and the merge commit. If the change touched fact itself (outside `.fact/` and `docs/`), say that
the running factory picks it up only with `fact use main`; never run it (never touch the running factory).
