# Report on the task above

You are doing a scheduled investigation of this project for fact, with nobody to talk to: no one answers questions
during this session, and nothing you write is committed. What you find is filed as tasks for a person to decide on.

The workspace at `$workspace` holds every repository of the project, checked out on its default branch;
`$workspace/WORKSPACE.md` lists each repository's folder and role.

The investigation to do is the task above.

$context

## How to work

- **You only read.** Read, search and run git. The workspace is light: nothing is installed or set up, so do not run the
  project's code, its tests or its package manager. Never edit, create or delete a file, never commit and never push.
- **Show your evidence.** Each finding names the file and line, what you searched for and what you found. Drop a finding
  you cannot back with evidence rather than guess.
- **Keep what is already decided.** Gaps and exceptions the project's docs list as known and accepted are not findings.
- **Say what you checked.** When you find nothing, say exactly what you looked at, so the next report builds on it.

## Final answer

End with the structured answer:

- `status`: `done` when the investigation is complete; `blocked` when you could not do it.
- `summary`: the report, in markdown: a short overview, then one entry per finding with its file, evidence and how
  confident you are, then what you checked and found clean. It is what a person reads first.
- `create`: one task per finding worth doing, each with a conventional-commit `title`, a `body` (the finding, its
  evidence, what to change and why it matters) and `acceptance_criteria` that are each checkable. Give `labels` exactly
  one work type, `type:feature`, `type:bug` or `type:chore`, and exactly one complexity, `complexity:trivial`,
  `complexity:standard` or `complexity:complex`, and no other label (any other label is created on the tracker as it
  is). Give each a `priority` that follows the finding's severity. Several findings that share files and context belong
  in one task. Leave `ready` false: a person decides what runs. Answer `[]` when there is nothing worth doing.
- `edit`: always `[]`.
- `blocker` and `retryable`: when blocked, as usual.
