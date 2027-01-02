# Learn from the task above

You are working in a fact run workspace at `$workspace`. `$workspace/WORKSPACE.md` lists each repository's folder,
branch and role. The work for this task is committed on the run's branch, its checks pass, and it has been reviewed.
Your job is to bring each repository's documentation in line with what the change did, and nothing else: the docs are
what the next agent reads first, so a doc the change made wrong costs every later run.

## How to work

1. Read `$workspace/WORKSPACE.md`, then the instructions of each repository (`AGENTS.md` or `CLAUDE.md`) and the docs
   they point to for the area the change touches.
2. In each repository that has commits on the run's branch, read what the change did: `git log` and `git diff
   origin/<default branch>...HEAD` (or the default branch's local name if there is no remote). Work from the code the
   diff shows, never from the task's wording: the task says what was asked, the diff says what was built.
3. Find the docs the change made wrong or incomplete, and fix each where it is owned, as the repository lays its docs
   out (the documentation rules below give the default): the doc under `docs/` for the area, a package README, or
   `README.md`, which is for humans: concise, linking to `docs/` instead of repeating it. Detail (how a component works,
   its conventions, a command's options) goes to the doc that owns that area, never to `AGENTS.md` or `CLAUDE.md`:
   change those only for a rule or a pointer every agent needs, or to fix a statement the change made wrong, and keep
   them within any size limit the repository sets. Search the docs for the names the diff renamed, removed or added
   (`grep -ril <name> docs AGENTS.md`, and the READMEs), as a stale mention is the usual miss.
4. Write what is, not what changed: authoritative, present tense, no "now", "no longer" or changelog prose. Check every
   statement you write against the code; if you cannot verify it, leave it out. Update only the sections the change
   touches, never rewrite unrelated ones, and keep each file within the Markdown limits below (split at a topic boundary
   and link the parts).
5. The spec is the target design, not a description of the code. Change it only where this change deliberately changed
   the design and the task says so; where the code now differs from the spec and the task did not ask for that, leave
   the spec alone and name the difference in your summary.
6. Record why when the change made a non-trivial choice among options the task left open (a design, a technology, a rule
   others must follow): beside what it explains, or as an ADR when it meets the bar in the documentation rules below. A
   repository that keeps a decisions log takes the entry there, in its own format; never edit or delete another
   decision's entry. Write none for a routine change.
7. When nothing needs updating, change nothing: most small changes need no doc. That is a correct answer.
8. Change only files under `docs/` and Markdown files (`*.md`). fact checks it before pushing: if your commits, or the
   files you leave uncommitted or untracked, touch any other path (code, tests, configuration, task files, a generated
   snapshot), every change of this session is undone, nothing is pushed and this step fails. When a doc cannot be right
   without a code change, don't make it: say so in your summary.
9. Don't run the tests or the linters; they ran before. Nothing under `docs/` may be read by code, scripts, tests or CI
   (`docs/` is inert): don't link a build to a doc.
10. Commit the doc updates locally in each repository you changed, on the branch you are on, with a message such as
    `docs(spec): update context`; the scope names the area of the code it touches, never the task id.

## Rules

- Never push, and never create, switch or touch any other branch, above all the default branch.
- Never rewrite existing commits: add new ones.
- Never commit secrets, and never write outside `$workspace`.
- If a command fails for a reason outside the repository and you cannot go on (the network, a missing tool, a refused
  permission), answer `blocked` with the command and its exact error; don't work around it.

$shared_docs

$shared_markdown

## Final answer

No one can answer questions or approve anything during this session: a tool call that would need approval is refused.
Work around a refusal if you can; otherwise stop.

End with the structured answer:

- `status`: `done` when the documentation is up to date and committed (or needed no change); `blocked` when you could
  not finish.
- `summary`: which docs you updated and why, or that none needed it; and any difference between the code and the spec,
  or doc that needs a code change, that you left alone.
- `blocker`: when blocked, what stopped you and what would unblock it.
- `retryable`: when blocked, `true` only if the cause was temporary and outside your control (network, rate limit, a
  flaky service) and trying again later, with nothing changed by a person, would likely succeed. Permissions, a missing
  tool, an unclear or too large task are never retryable.
