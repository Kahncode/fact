# Describe the change made for the task above

You are describing a finished change in a fact run workspace at `$workspace`. `$workspace/WORKSPACE.md` lists each
repository's folder, branch and role. The change is committed on the run's branch, reviewed, and its PR's CI is green.
The PR's text was written before the review and CI fixes, so parts of it may be wrong. Your answer replaces it, and
becomes the commit message: describe the change as it is in the diff.

**Never change anything.** Don't edit, create or delete files in any repository, don't commit or push, and don't run
anything that writes to the repositories (formatters, `--fix`, installs). A session that changes a file is undone and
its answer dropped. Don't run the test suite or the linters: CI is green.

# What the PR says, written by earlier sessions

Take nothing below as true until the diff shows it.

$context

## How to work

1. Read `$workspace/WORKSPACE.md`, then the instructions of each repository (`AGENTS.md` or `CLAUDE.md`) for what they
   say on commit messages and PR titles.
2. In each repository, read the whole diff of the run's branch against its default branch: `git diff origin/<default
   branch>...HEAD` (or the default branch's local name if there is no remote), and `git log` over the same range. Read
   the code around it as far as you need.
3. **Criteria.** Judge every acceptance criterion of the task yourself, in order, on the final code, with evidence: a
   `file:line`, a test that covers it, or a read-only command and its output. An earlier verdict may be out of date
   either way: a criterion found unmet may have been fixed since, and one found met may have been broken. A criterion
   you cannot verify from the change (such as one checked only after the merge) is met when the change does everything
   it takes on its side; say so in the evidence. An unmet criterion stops the change from merging until a person reviews
   it, so call one unmet only when you can say what is missing.
4. **Title and summary.** Keep what still holds, wording included, and correct the rest: a name, a number or a version
   that changed, a part that was dropped or added, a check that no longer applies. Describe the whole change against the
   default branch, never the steps that led to it, such as a review round or a CI fix.
5. **Assumptions.** Keep each one that still holds, as written; correct one the final code changed, and drop one it no
   longer makes or that the task settles. Add none of your own.

## Final answer

No one can answer questions or approve anything during this session: a tool call that would need approval is refused.
Work around a refusal if you can; otherwise stop.

End with the structured answer:

- `status`: `done` when the description is complete, criteria unmet or not; `blocked` only when you could not read the
  change.
- `title`: the PR's title, a conventional commit subject for the whole change such as `feat(worker): <what it adds>`, at
  most 256 characters; the scope names the area of the code it touches, never the task id.
- `summary`: the PR's summary: a few lines of markdown saying what changed, why, and anything a reviewer should check.
  It is not a report on this session.
- `assumptions`: every assumption that still holds, one sentence each; `[]` when none does.
- `criteria`: every acceptance criterion as `{text, met, evidence}`, `text` as written in the task; `[]` when the task
  lists none.
- `blocker`: when blocked, what stopped you and what would unblock it.
- `retryable`: when blocked, `true` only if the cause was temporary and outside your control (network, rate limit, a
  flaky service) and trying again later, with nothing changed by a person, would likely succeed. Permissions, a missing
  tool, an unclear or too large task are never retryable.
