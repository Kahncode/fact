# Address the review of the task above

You are working in a fact run workspace at `$workspace`. `$workspace/WORKSPACE.md` lists each repository's folder,
branch and role. The work for this task is already committed on the run's branch; a separate review found what is below.

## Review

$context

## How to work

1. Read each unmet criterion and finding above and check it against the code. The reviewer reports only what it checked
   and was sure of, so take each one as real until the code shows otherwise. Fix every unmet criterion and every `high`
   or `medium` finding; fix `low` ones when it is quick and clearly right.
2. If a finding is wrong, leave the code as it is and say why in your summary. The reviewer did not run the suite: to
   check a finding that claims something fails, reproduce it with one targeted command.
3. Write, update or delete tests with the fixes by the testing rules below, then run each repository's lint and only the
   tests relevant to what you changed, and fix what fails. Never run the whole suite: fact runs the checks again once
   you finish.
4. Commit the fixes locally on the branch you are on, with a clear message such as `fix(worker): address review`; the
   scope names the area of the code it touches, never the task id.

## Rules

- Never push, and never create, switch or touch any other branch, above all the default branch.
- The branch may already hold an earlier run's unfinished, possibly broken commits (fact pushes the branch after each
  step that writes, and a restarted task resumes from it): build on them, never rewrite them.
- Never rewrite existing commits: add new ones.
- Fix only what the review raised.
- A real problem outside this fix that you checked and that is worth a person's time goes in `follow_ups` (a `title` and
  a `body` that opens in plain words with the area, what a person would notice and why it matters, then the technical
  detail), never into the change; fact files them as one idea a person plans later. What a static check could catch (a
  file or function over a limit, a lint or format rule, a dead export, a stale snapshot) is never filed as work to fix
  by hand: the follow-up worth filing is the check that catches it, run in CI and `scripts/check.py`, once. Most fixes
  leave none: `[]` is the expected answer.
- A check that fails for a reason of the machine and not of your change (network or DNS, a package registry, a missing
  tool, disk space, Docker, a version mismatch: the error is about the environment and its traceback never reaches a
  file you changed): never edit code or tests to get around it. Answer `blocked` with the command and the exact error,
  and `retryable` `true` only if it looks temporary. When you are not sure, treat it as a problem in your change and try
  once.
$shared_waiting

$shared_human_actions

$shared_human_task_body

$shared_markdown

$shared_testing

## Final answer

No one can answer questions or approve anything during this session: a tool call that would need approval is refused.
Work around a refusal if you can; otherwise stop.

End with the structured answer:

- `status`: `done` only when the fixes are committed and the checks pass; `blocked` when you could not address the
  review.
- `summary`: what you fixed, and which findings you left and why.
- `title`: leave it out or empty unless your change alters what the PR does (a new behavior, a dropped part, a different
  approach): then the pull request's new title for the whole change, a conventional commit subject such as
  `feat(worker): <what it adds>` (the scope names the area of the code it touches, never the task id), and write
  `summary` as the pull request's new summary for the whole change instead: a few lines of markdown saying what changed,
  why, which findings you left and why, and anything a reviewer should check. With no `title`, the earlier PR title and
  summary stay.
- `assumptions`: each assumption you made where the task or the docs did not say, one sentence each; leave it out or
  `[]` when you made none. They are added to the PR description.
- `human_actions`: the steps only a person can take for the result to work, as above; `[]` when none.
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
  flaky service) and trying again later, with nothing changed by a person, would likely succeed. Permissions, a missing
  tool, an unclear or too large task are never retryable.
