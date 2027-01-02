# Prompts

The prompt templates of this project's agent steps, and what fact adds to each. A prompt holds only what its step does:
the task comes from the framework, and the prompt calls it "the task above".

## The task block

Every new session's first prompt starts with the same block, then the step's prompt:

- `# Task <key>: <title>`;
- `## Labels`: every label the task carries, `fact:*` ones too, or `(none)`. They are hints the agent weighs against the
  task's text;
- `## Description`: the task's body;
- `## Acceptance criteria`: one line each, or `(none listed)`;
- `## Handoff from the previous run, which <ended>`: the note of the task's latest finished run, whatever its outcome.
  There is none for a first run, after a forced stop or after a planning draft discarded, ended by End chat or settled
  by an answer on its task.

No other tracker data goes in. The task's comments are untrusted input, and its parent and dependencies are left out
too.

A resumed session, such as an interactive turn or one resumed after a question or a stop, already has the block and gets
none again.

## Placeholders

The prompt is `.fact/prompts/<name>.md`, rendered with Python's `string.Template`:

| Placeholder | Value |
| --- | --- |
| `$context` | Text the workflow passes, such as failing check output |
| `$workspace` | The workspace root, which holds `WORKSPACE.md` and every repository's clone |
| `$stage_id` | The step's stage, such as `implement` |
| `$shared_<name>` | The whole text of `.fact/prompts/shared/<name>.md` |
| `$sdk_api` | The SDK snapshot of the worker's fact version, for a prompt that writes `.fact/` |

Write `$$` for a literal `$`. An unknown placeholder fails the step. So do the former task placeholders (`$task_id`,
`$task_title`, `$task_body`, `$acceptance_criteria`, `$task_labels`, `$handoff`), with an error saying to delete them.

Prompts are read from the run's branch, so a change to a prompt applies to the run that makes it. One the home
repository lacks is read from the base it extends.

## Shared texts

A rule every session must follow is in its prompt, never in a skill or a file the agent may not open. Text several
prompts need is one file, `shared/<name>.md`, which each prompt places with `$shared_<name>`.

fact puts the text there whole, as written; a `$` in it stays. It is read where the prompt is, so a project extending
fact's `.fact/` gets these texts, and replaces one with its own file at the same path. `fact-check` refuses a prompt
naming a missing one.

- `shared/testing.md`, in `implement`, `fix_checks`, `fix_ci`, `review` and `address_review`: how to write and review
  tests. A repository's own rules add to it.
- `shared/removing.md`, in `implement` and `review`: a change removes what it makes useless.
- `shared/docs.md`, in `learn` and `chat`: where each fact goes, and how docs are written.
- `shared/markdown.md`, in every prompt whose session writes files (`implement`, `fix_checks`, `fix_ci`,
  `address_review`, `resolve_conflicts`, `learn` and `chat`): how long a Markdown line and file may be.
- `shared/breakdown.md`, in `chat` alone, which would be over the file limit with it: how a plan is cut into tasks and
  ordered for the scheduler.
- `shared/human_actions.md`, in `implement`, `fix_checks`, `fix_ci` and `address_review`: what a human action is, and
  how it differs from `blocked`.
- `shared/waiting.md`, in `implement`, `fix_checks`, `fix_ci`, `review`, `address_review` and `resolve_conflicts`: how
  to wait for a command or a subagent, and to finish it before the final answer.
- `shared/human_task_body.md`, in the same four and `chat`: how to write a human task's body, with its links and values.
  People's own sessions read it too ([Writing issues](../../docs/guides/issues.md#work-only-a-person-can-do)).

`testing.md`, `docs.md` and `markdown.md` are copies of the `kahnclaude` plugin's rules, which people's own sessions
follow: change each with its copy. The plugin is not installed in the sandbox, because every project's runs would then
depend on Claude Code and on a repository outside the pinned fact version.

## The answer

Every session ends with a structured answer, checked against a JSON schema. It becomes the step's `outputs`, at most 64
KiB, and decides the step's outcome. A session that ends without one is `failed_error`.

- `status` (required): `done` makes the step `passed`. `nothing_to_do` passes it with no change. `blocked` makes it
  `needs_human`.
- `summary` (required): markdown, the step's summary.
- `reason`: required with `nothing_to_do`, else the step is `failed_error`. A run that then ends with no change ends
  `nothing_to_do` and closes its task with it.
- `blocker`: when blocked, what stopped the agent and what would unblock it.
- `retryable`: when blocked, whether a later attempt would likely succeed with nothing changed by a person. fact then
  resumes the session once, after a delay.
- `human_need`: when blocked on a person, `action` or `instruction`.
- `action`: the steps only a person can do. They do them and answer Done, which resumes the session.
- `question`: what only a person can tell or decide. Their answer resumes the session.
- `options`: with a `question`, 2 to 4 answers to pick from, each a `label` and its `meaning`, at most one
  `recommended`. The card answers with one click, and on the issue their number does. None for an open question.

Without a `question` or an `action`, the `blocker` is asked as it stands. With none of them, `blocked` ends the run
`needs_human`. `describe_change`, `classify`, `converse` and `report` sessions never ask. How a person is asked is in
`docs/as-built/agent-sessions.md`.

`<name>.schema.json` beside a prompt adds fields: an object with `properties` and an optional `required` list. fact's
own fields win over one of the same name. Larger data belongs in a file the workflow stores as an artifact.

Sessions run headless, so a tool call that would ask for approval is refused and kept in `outputs.permission_denials`. A
prompt tells its agent to answer `blocked` when that stops it.

## The prompts

A name followed by fields has a schema adding them; `*` marks a required one.

Writing sessions may also answer `follow_ups`, a list of `{title, body}`: real problems outside the task, filed as one
idea at the run's end. `implement`, `fix_checks`, `fix_ci` and `address_review` have it.

The same four may answer `human_actions`, a list of `{title, body}` too: steps only a person can take for the task's
result to work (a repository setting, a secret, an account), also when nothing in the repository needs changing. fact
files each as its own human task (`type:human`, `fact:needs-human`), blocked by the run's task, so it reaches the Inbox
once the task is done. A step the session cannot go past is not one: it answers `blocked` instead. An item with any
other field is refused and listed on the step. `[]` is the usual answer.

- `implement.md` (`title`, `spec_ambiguous`*, `assumptions`*, `follow_ups`, `human_actions`): do the task to its
  acceptance criteria and commit. `title` and `summary` are the PR's text. The assumptions of every session are listed
  in the PR.
- `fix_checks.md` (`assumptions`, `follow_ups`, `human_actions`): fix the failing checks in `$context`, which has the
  end of each one's output and the path of its whole log, and commit.
- `review.md` (`criteria`*, a list of `{text, met, evidence}`; `findings`*, a list of `{severity: low|medium|high, file,
  line, message}`): judge the change against the criteria and the repository's rules, answering only what it checked. It
  changes no code and never runs the whole suite. An answer that does not parse is `failed_error`.
- `address_review.md` (`title`, `assumptions`, `follow_ups`, `human_actions`): fix the unmet criteria and findings in
  `$context` and commit. It answers a `title` only when its change alters what the PR does; `title` and `summary` then
  replace the PR's.
- `fix_ci.md` (`assumptions`, `follow_ups`, `human_actions`, `temporary_cause`): fix the failing CI jobs in `$context`,
  which has each job's link, an excerpt of its log and the path of the whole log. fact pushes the commit and reads CI
  again. A failure outside the repository, such as a runner outage or a missing secret, is `blocked`. A temporary one
  also gives `temporary_cause` (`infrastructure`, or `flaky_test` with each test's id, error and job link): fact then
  re-runs the failed jobs once per head commit instead of asking, and files each flaky test as an idea. The context says
  when the jobs were re-run already.
- `resolve_conflicts.md`: conclude the merge of the base left in progress, with the unmerged files in `$context`. Commit
  the merge, never abort it.
- `learn.md`: bring the docs in line with the branch's change, and commit. It may change only `docs/**` and `**/*.md`;
  fact restores and fails a session that touched another path. It writes no PR text.
- `describe_change.md` (`title`*, `assumptions`*, `criteria`*, a list of `{text, met, evidence}`): read only, once CI is
  green, describe the change again from its final diff. `$context` is what the PR says so far. With `summary`, its
  answer replaces the PR's title, summary, assumptions and criteria. An unmet criterion sends the PR to a person's
  review, and so does an answer that does not parse. A session that changed a file is undone and its answer dropped.
- `classify.md` (`risk`* `high|low`, `risk_reason`*, `door`* `one_way|two_way`, `door_reason`*, `security_findings`*, a
  list of `{file, line, message}`, `risk_confidence`*, `door_confidence`* and `security_confidence`*, each 0 to 1): read
  only, judge the whole change set once CI is green. An answer that does not parse asks for a person's review.
- `review_reply.md` (`decision`* `implement|reply`, `replies`*, a list of `{comment_id, body}`, `instructions`*): read
  only, answer a person's review on a PR. `$context` holds the review and the comments, each under its id. fact posts
  the replies; `implement` sends the run through implement again with `instructions`. A failed session ends the run.
- `answer.md` (`decision`* `continue|ask|stop`, `reply`*, `instructions`*): read only, read maintainers' comments
  answering a blocked agent's question. `continue` resumes the session, `ask` waits for the next comment, `stop` ends
  the run `needs_human`. A failed session changes nothing, and the run keeps waiting.
- `dedupe_follow_ups.md` (`decisions`*, a list of `{follow_up, decision, key, text, why}`, `decision`
  `new|adds_to|covered`): read only, at a run's end, compare its follow-ups and human actions (numbered after the
  follow-ups) with the project's open tasks, human tasks included, which `$context` holds as untrusted data. A human
  action is `new` or `covered`, never `adds_to`. It never asks, and its workspace is a checkout without setup. When its
  answer cannot be used, every follow-up and human action is filed as new.
- `code_quality.md` (`score`*, 0 to 1, `reason`*): the judge of the stock scorer `code_quality` (`../scorers/`), read
  only. It scores one run's diff against its rubric and the run's task, which `$context` holds as untrusted data;
  `reason` is the score's note.
- `chat.md` (`plan_complete`*): every chat, whatever it was opened on, a gate and results included, rendered once, for
  its opening turn. It holds the planning method, how a gate is answered, how results are read and which ending to
  propose, and how the project's `.fact/` is changed: for that it sends the agent to fact's docs for agents, files the
  workspace holds in `fact-docs/` (`fact_docs` on the workflow), as every chat would otherwise pay for the length of
  `$sdk_api`. Each later turn's prompt is the person's message, after fact's notes. `reply`, `questions` (what it asks
  the person) and `output`, the proposal, come from the step's own schema: `chat.schema.json` must never name
  `questions` or `output`, which would replace them.
- `report.md` (`create`*, `edit`*): the unattended `report` workflow's stage prompt. The task's body says what to look
  for, `summary` is the report and `create` the tasks to file. `report.schema.json` is a copy of what a report may use
  of `Proposal.model_json_schema()` (never `close`): regenerate it when `fact.core.proposal` changes.
- `security_report.md`, `architecture_deletions_report.md`, `architecture_abstractions_report.md`,
  `code_health_report.md`: the bodies of scheduled tasks that `report` runs, declared in `../schedules/`. They are read
  as a task's body, so no placeholder is filled in them. A finding that needs a decision begins its body with `Needs a
  decision:`. The two architecture reports run twice a month. `code_health_report` runs monthly and compares two of
  [tare](https://github.com/Kahncode/tare)'s daily records, on the branch `tare-data`: the fields it names are tare's,
  so a renamed one is changed there too. `security_report` has no file in `../schedules/`: its findings would be public
  issues. #928 adds it back once they can be filed privately.
