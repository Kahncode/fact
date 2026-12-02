# Agent prompts get the task's labels as `$task_labels`, a hint and nothing else of the tracker

**What:** #495 (932f727). `Task.labels` (`fact.core.types`) holds every label the task carries, `fact:*` ones too, in their order: `GitHubIssuesSource.get` fills it from the issue, the API's `mirror.internal.task_of` from the internal task's mirror row, so a resumed or scheduled run's task has them too. `fact.worker.prompts.variables` adds `$task_labels`, one `- ` line per label, or `(none)`. The `implement` prompt (fact's own and the SDK template's) shows them under `## Labels` and says in "Work out what the task asks for" that a label is a hint the person chose (`type:bug` suggests a bug fix) that the task text overrules. Listed in `.fact/prompts/README.md` and `worker/README.md`. fact 0.11.2.

**Why:** a person labels a task `type:bug` or `complexity:complex` on purpose, and a session could not see it. A label can be wrong, so the prompt makes it a hint, never an instruction.

**Choices:** no other tracker data becomes a placeholder: not the comments (untrusted input), the parent or epic text, or the dependencies' summaries. Only `implement` uses `$task_labels` for now; other prompts can add it later.
