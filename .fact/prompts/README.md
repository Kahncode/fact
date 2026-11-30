# Prompts

Prompt templates for this project's agent steps. `agent_step` renders `.fact/prompts/<prompt_name>.md` from the home repository's clone in the workspace with Python's `string.Template`:

| Placeholder | Value |
| --- | --- |
| `$task_id`, `$task_title`, `$task_body` | The task |
| `$acceptance_criteria` | The task's criteria, one `- ` line each |
| `$context` | Text the workflow passes, such as failing check output |
| `$workspace` | The workspace root, which holds `WORKSPACE.md` and every repository's clone |
| `$stage_id` | The step's stage, such as `implement` |
| `$handoff` | After a stopped run of the task: its handoff note (a `## Handoff from a stopped run` section with the reason, the last stage reached, the last commit pushed in each repository, the open PRs and each agent step's summary); empty otherwise |

Write `$$` for a literal `$`; an unknown placeholder fails the step.

Prompts are read from the run's branch, like `repo.yaml`, so a change to a prompt applies to the run that makes it.

Every agent session ends with a structured answer, a JSON object the harness validates against a schema (Claude Code's `--json-schema`); it becomes the step's `outputs` (at most 64 KiB) and decides the step's outcome:

- `status` (required): `done` makes the step `passed`; `blocked` makes it `needs_human`. A session that ends without a structured answer is `failed_error`.
- `summary` (required): markdown, the step's summary.
- `blocker`: when blocked, what stopped the agent and what would unblock it.
- `retryable`: when blocked, whether a later attempt with nothing changed by a person would likely succeed (a temporary problem). `AgentSteps.session` then resumes the session once, after a delay.
- `question`: when blocked because only a person can give the information or the decision needed, the question to ask them. `AgentSteps.session` asks it on the task (`fact.sdk.asking`: posted on the issue with `fact:needs-human`, answered by maintainers mentioning the App, read by an `answer` session, or in fact's Inbox) and resumes the same session with the answer (`## A person answered your question`, the instructions and the thread). Without a `question`, `blocked` ends the run `needs_human`. `implement`, `fix_checks`, `fix_ci`, `address_review` and `resolve_conflicts` tell the agent about it; `classify` and `converse` sessions never ask.

`<name>.schema.json` next to a prompt adds fields to that answer: an object with `properties` and an optional `required` list. Larger data belongs in a file the workflow stores as an artifact.

Sessions run headless: nobody is asked for approval, so a tool call that would prompt is refused, logged in the step's log and kept in `outputs.permission_denials`. Prompts should tell the agent to report `blocked` when that stops it.

- `implement.md` (+ `implement.schema.json`, adds `title` and the required `spec_ambiguous` and `assumptions`): implement the task to its acceptance criteria and commit locally; its `title` and `summary` are the PR text when `learn` gives none. `AgentSteps.session` keeps every passed session's `assumptions` (fix sessions may add some: `fix_checks`, `fix_ci` and `address_review` have an optional `assumptions` in their schema) and whether one found the spec ambiguous; the PR description lists them under `## Assumptions`, absent when there are none.
- `fix_checks.md` (+ `fix_checks.schema.json`, adds optional `assumptions`): fix the failing checks in `$context` and commit.
- `review.md` (+ `review.schema.json`, adds `criteria` and `findings`): review the change with the `review` skill against the acceptance criteria, writing `$workspace/review.json`; never changes code. `criteria` is a list of `{text, met, evidence}`, `findings` a list of `{severity: low|medium|high, file, line, message}`; `fact.sdk.review.parse_review` turns a passed step whose answer does not parse into `failed_error`.
- `address_review.md` (+ `address_review.schema.json`, adds optional `assumptions`): fix the unmet criteria and findings in `$context` (from `fact.sdk.review.review_context`) and commit.
- `fix_ci.md` (+ `fix_ci.schema.json`, adds optional `assumptions`): fix the PR's failing CI jobs in `$context` (from `fact.sdk.failures.ci_failure_context`: each job's name, conclusion, link and the end of its log) and commit; fact pushes it and waits for CI again. `blocked` for a failure outside the repository (runner outage, missing secret).
- `resolve_conflicts.md`: conclude the merge of the default branch that `sync_base` left in progress, with the unmerged files of each repository in `$context` (from `fact.sdk.base_sync.conflict_context`); commit the merge, never abort it. fact checks it is concluded, runs the checks again and pushes.
- `classify.md` (+ `classify.schema.json`, adds the required `risk` (`high`|`low`), `risk_reason`, `door` (`one_way`|`two_way`), `door_reason` and `security_findings`, a list of `{file, line, message}`): a read-only session, once CI is green, judges the whole change set from its diff (read with `git diff`), the task and its criteria, and `$context` (from `fact.sdk.classification.classify_context`: the review's verdict and findings, the assumptions and the rules' signals). `fact.sdk.classification.decide` turns the answer and the signals into the route; a session that does not pass or whose answer does not parse routes to `human_review`.
- `review_reply.md` (+ `review_reply.schema.json`, adds the required `decision` (`implement`|`reply`), `replies`, a list of `{comment_id, body}`, and `instructions`): a read-only `converse` session (`fact.sdk.converse`) once a reviewer requests changes on a PR. `$context` holds the review and every person's comment on the PR since fact last pushed (or last replied), each under a heading with its id (`fact.sdk.converse.comments_text`). fact posts the replies as `fact[bot]` (in their thread for an inline comment, else a PR comment), then `implement` sends the run through implement again with `instructions` and the comments as `$context` (from `fact.sdk.review_wait.rework_context`, starting `## Review round`), and `reply` changes nothing. A session that does not pass, or whose answer does not parse, ends the run.
- `answer.md` (+ `answer.schema.json`, adds the required `decision` (`continue`|`ask`|`stop`), `reply` and `instructions`): a read-only `converse` session each time maintainers answer a blocked agent's question on the issue by mentioning the App. `$context` holds the question and every maintainer comment mentioning the App since it was asked (`fact.sdk.converse.comments_text`). fact posts `reply` on the issue as `fact[bot]` (quoting the latest comment); `continue` removes `fact:needs-human` and resumes the blocked session with `instructions` and the thread, `ask` waits for the next mention, `stop` ends the run `needs_human`. A session that does not pass, or whose answer does not parse, changes nothing: the run waits for the next mention or the Inbox.
- `learn.md` (+ `learn.schema.json`, adds `title`): run the `learn` skill unattended on the branch's diff range with the output path `$workspace/pr.json`, commit the doc updates, and answer the PR `title` and `summary`, which `Standard` puts on the PR.
- `security_checkup.md`: the body of the scheduled task `fact:fact/security_checkup` (`.fact/schedules/security_checkup.yaml`, weekly, run by `standard`), read as its `$task_body`, not rendered as a template: check the repository for exposed secrets, missing `.gitignore` entries, unsafe patterns and breaks of the trust rule (`docs/spec/14-dogfooding-and-safety.md`), and fix what it finds.
