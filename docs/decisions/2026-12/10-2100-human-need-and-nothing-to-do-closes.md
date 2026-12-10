# A blocked agent says what it needs from a person, and nothing to do closes the task

**What:** the shared answer schema (`fact.worker.prompts.BASE_OUTPUT_SCHEMA`) has three statuses. `done` stays. `nothing_to_do` comes with a required `reason`. `agent_outcome` makes it a passed step whose summary is the reason, and a step with no reason fails (`failed_error`). `blocked` gains `human_need` (`fact.core.enums.HumanNeed`: `action` or `instruction`), with `action` (the steps a person must take) or `question`.

`fact.sdk.asking.need_of` replaces `question_of` and returns a `Need`. It reads an action when there are steps, else the question, else the blocker as it stands (an instruction). `AskSteps.ask_person` takes the `Need`:

- The gate's details carry `human_need`, plus `action` or `question`.
- The issue comment says what fact asks: do this, then say it is done; or answer this question.
- The `answer` session's context names the need.
- After an action, the session is resumed with `## A person did what you asked` and the person's instructions.

The session records why the run has nothing to change on `Run.nothing_to_do`: the reason of a `nothing_to_do` answer, or the summary of a session resumed after an action's Done. `LifecycleSteps._result` ends a run `nothing_to_do` with that summary in two cases: the run has no output, or the agent said so and the run's only output is the `tasks` its follow-ups filed. Task event `nothing_to_do` leaves `HELD_ENDS`. It comments the run and its reason (with the keys it filed), closes the task as completed and removes `fact:needs-human`. `InternalTasks.close` never closes a scheduled task. The warning `run_finished` stays, and no `task_held` is sent. Version 0.19.0.

**Why:** two runs ended at a question gate with nothing to ask: work only a person could do (#423) and a task already done on `main` (#874). Approving resumed a session that had nothing to do; rejecting held the task. Decided with the maintainer on 10 Dec 2026, in the task's model. The schema does not encode "`reason` is required with `nothing_to_do`" as JSON Schema `if`/`then`, because Codex's strict output mode does not take it, so the outcome enforces it instead.

**Choices:**
- A run whose agent answered `nothing_to_do` but filed follow-ups still ends `nothing_to_do` and closes its task, not `succeeded`/`completed`. The task says the run ends `nothing_to_do` and that follow-ups are filed as on any end.
- After an action's Done, the run's summary is the resumed session's summary.
- `human_need: action` without `action` steps is asked as an instruction (its `question`, else its `blocker`).
- A planning run that ends `nothing_to_do` reports nothing to its task, which is the one it plans. It used to be held.
- The gate's details keep `question` only for an instruction and use `action` for an action. The UI's cards by need are a task of their own.
