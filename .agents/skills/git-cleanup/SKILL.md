---
name: git-cleanup
description: Remove done worktrees and local branches, then put a clean default checkout back on main, pulled.
scope: project
disable-model-invocation: true
---

# Git cleanup

`scripts/worktree_cleanup.py` decides what is done; read its docstring for the rules (a worktree goes when it is clean
and its PR merged or closed, its upstream gone, or it holds nothing `origin/main` lacks; never the main checkout, a
branch with an open PR or unique commits, or the factory's pins). This skill adds the judgement the script lacks:
a clean worktree may be one a live session is about to use.

Run everything against the default checkout (`<root>`: the first `worktree` line of `git worktree list --porcelain`).

## 1. Default checkout back to main

`git -C <root> status --porcelain` and `branch --show-current`:

- Uncommitted changes: leave it as it is and say so.
- Clean, on another branch: `git -C <root> checkout main`, then `git -C <root> pull --ff-only`.
- Clean, on `main`: `git -C <root> pull --ff-only`.

This comes first so the branch it left can be judged below. A `fact dev` started unpinned from `<root>` runs that
checkout's code: if one runs, ask before switching. A pinned factory is not affected.

Done when: `<root>` is on an up-to-date `main`, or you said why it stays.

## 2. Dry run

`uv run python scripts/worktree_cleanup.py --dry-run` from `<root>`. Then mark every `remove` line that may be in use:

- the worktree this session runs in;
- a worktree with activity in the last 24 hours (`git -C <path> reflog -1 --date=iso`, and the folder's
  modification time): a session that just started has a clean worktree at `origin/main`, which the script calls done.

## 3. Confirm and remove

Show the user the list: what goes and why, what is marked in use, and what is kept with its reason. Ask before
removing anything marked in use.

- Nothing to spare: run the script without `--dry-run`.
- Some to spare: remove the others yourself, each with `git -C <root> worktree remove <path>` then
  `git -C <root> branch -D <branch>`, and each branch-only line with `git -C <root> branch -D <branch>`.

## 4. Kept leftovers

For each branch kept for "unique commits", check whether its content already landed through a squash merge: `git -C
<root> diff origin/main <branch> -- $(git -C <root> diff --name-only origin/main...<branch>)` empty, or differing only
where `main` moved on since. List those as safe to delete and delete them only when the user says so.

Report: what was removed, what was kept and why, and where `<root>` stands.
