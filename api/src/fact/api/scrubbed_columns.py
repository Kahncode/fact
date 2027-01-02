"""
Which database columns the API scrubs before it stores them.

`fact.api.scrubbing` scrubs `SCRUBBED`; `fact.api.exempt_columns` names every other text and JSON column with its
reason, and `api/tests/test_scrubbing.py` fails on a column in neither.
"""

# `table.column` of what agents and people wrote
SCRUBBED = frozenset({
    "audit_log.detail",  # a person's gate note, instructions, a stop reason
    "chat_requests.call",  # the body a chat's agent sent
    "factory_halt.reason",  # a person's reason for halting the factory
    "lost_runs.note",  # a refused restart's error
    "notifications.title",
    "notifications.body",
    "notifications.chat",  # its button's label and message, in a workflow's words
    "notifications.held_reason",
    "notifications.review_reasons",  # a classifier's reasons, an agent's words
    "notifications.refusal",  # a refused version's error, from the project's code
    "pending_instructions.body",
    "pool_audit_log.detail",  # what a machine lacks, in a workflow's words
    "pool_pauses.reason",
    "harness_pauses.reason",
    "reported_commands.commands",  # the descriptions of a repository's skills, from its files
    "projects.chat_choices",  # names and labels from the project's code
    "runner_heartbeats.hold",  # why a runner has no free slot, with a load error from the project's code
    "run_outputs.url",
    "run_outputs.data",  # outputs and proposals
    "run_scores.note",  # a judge's reason
    "runs.handoff_note",  # how the run ended, in its agents' words
    "runs.end",  # the run's summary and outputs
    "steps.inputs",  # what a step was given: task text, a person's message
    "steps.instructions",  # a person's instructions an agent step received
    "steps.outputs",  # summaries, answers, a gate's note
    "task_messages.body",  # the conversation
    "task_messages.questions",  # what the agent asks in it
    "task_messages.answers",  # a person's, in their own words too
    "task_messages.files",  # their names, an agent's words
    "tasks.title",  # the tracker's text, a person's
    "tasks.body",
    "tasks.chat_about",  # its name: a task's title or a step's name, in a person's or a workflow's words
    "tasks.route_held_for",  # a routing error, from the project's code
    "upgrade_restarts.note",
})  # fmt: skip
