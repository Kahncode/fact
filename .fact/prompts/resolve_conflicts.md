# Resolve merge conflicts for the task above

You are working in a fact run workspace at `$workspace`. `$workspace/WORKSPACE.md` lists each repository's folder,
branch and role. The work for this task is committed on the run's branch. The default branch moved on meanwhile, and
GitHub can no longer merge the PR, so fact started merging the default branch into the run's branch (`git merge
origin/<default branch>`). The merge stopped on conflicts and is still in progress.

## Conflicts

$context

## How to work

1. In each repository listed above, run `git status` and `git diff` to see the conflicts. `git log --oneline
   HEAD..MERGE_HEAD` shows what the default branch brought in; `git log --oneline MERGE_HEAD..HEAD` shows this task's
   work.
2. Resolve every conflict so that both sides' intent survives: the default branch's changes are already merged and
   reviewed, so keep them, and re-apply this task's change on top. In docs and lists, usually keep both entries. A
   conflict in a generated file (a lockfile, an API snapshot, generated types) is resolved by regenerating it with the
   repository's own command (`AGENTS.md` lists them), never by merging its text. Remove every conflict marker.
3. Check that the result still holds together. Changes can merge cleanly and still contradict each other (the same name
   or route added twice, a call to something the default branch renamed), so read the merged result around each
   conflict. Run lint, and only the tests relevant to the files the conflicts touched: never the whole suite, fact runs
   the checks again once you finish.
4. `git add` the resolved files, then conclude the merge with `git commit --no-edit`. fact checks the result, runs the
   checks again, and pushes it.

## Rules

- Never push, and never create, switch or touch any other branch, above all the default branch.
- Never abort the merge (`git merge --abort`), rebase, or reset: conclude the merge in progress.
- Never rewrite existing commits.
- Change only what resolving the conflicts needs.
- A check that fails for a reason of the machine and not of your change (network or DNS, a package registry, a missing
  tool, disk space, Docker, a version mismatch: the error is about the environment and its traceback never reaches a
  file you changed): never edit code or tests to get around it. Answer `blocked` with the command and the exact error,
  and `retryable` `true` only if it looks temporary. When you are not sure, treat it as a problem in your change and try
  once.
$shared_waiting

$shared_markdown

## Final answer

No one can answer questions or approve anything during this session: a tool call that would need approval is refused.
Work around a refusal if you can; otherwise stop.

End with the structured answer:

- `status`: `done` only when the merge is committed with no conflict left; `blocked` when you could not resolve it, such
  as two changes that cannot both hold and need a person to choose.
- `summary`: which files conflicted, and how you resolved each.
- `blocker`: when blocked, what stopped you and what would unblock it.
- `human_need`: when blocked on something only a person can give: `action` when only a person can do the work (an
  account, a secret, a setting, their own machine), `instruction` when you need information or a decision. Leave it out
  for any other blocker.
- `action`: with `human_need` `action`: the steps the person must take, self-contained and in order, as you would write
  them on the issue. fact asks them on the task; once the person answers Done (with optional instructions), this session
  is resumed to check what it can and carry on.
- `question`: with `human_need` `instruction` (the task is unclear, two readings change what gets built): the question
  to ask, self-contained, as you would ask it on the issue. fact asks it on the task and resumes this session with the
  answer.
- `options`: with a `question` whose answer is one of a few known ones: those 2 to 4, each a short `label` with its
  `meaning` in a line, and `recommended` on the one you would take. The person answers with one click, or in their own
  words. Leave it out when the question is open: never invent options to fill it.
- `retryable`: when blocked, `true` only if the cause was temporary and outside your control (network, rate limit, a
  flaky service). A conflict that needs a person's choice is never retryable.
