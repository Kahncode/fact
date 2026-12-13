# Naming: never "kind"

Never write the word `kind` in fact: not in code, a database column, an API field, a config key, UI copy, a doc or a comment. It names nothing: out of context a reader (and an agent) cannot tell what it classifies. Name the thing by what it is, qualified by its owner. A bare `type` is just as vague, so it is not the replacement either (decided 2 Dec 2026, `docs/spec/16-decisions.md`, No "kind" in names).

## The rule

1. **Say what it is.** Prefer the specific noun: a step's `executor`, a session's `action`, a task key's `prefix`, a gate's `stage`.
2. **Else `<owner>_type`**, with the owner in the name wherever the name stands alone: a variable, parameter, constant, enum, component, column, query parameter or JSON field: `notification_type`, `NotificationType`, `NOTIFICATION_TYPE_FILTERS`, `NotificationTypeIcon`, `output_type`, `author_type`, `PoolType`. In TypeScript, `notificationType`.
3. **The one exception is a config key directly under its owner's own key**, with the pydantic model that reads it: `task_source: {type: github}`, `pools.<name>.type`. The parent names the owner.
4. **A discriminated union names its tag after the union**: `Command.commandType`, `TranscriptItem.itemType`, `RecentItem.itemType`; not `{kind: "go"}`.
5. **In prose, plain English**: "a sort of", "what the wait is for", "the notification's type". The rule applies to the word wherever it is written; the only places it stays are this file and the rule that names it (`AGENTS.md`), past migrations (never edited), dated records (`docs/decisions*.md`, interview quotes in `docs/brand/modules/`) and what a third party defines.
6. **Do not reuse a word that already means something else here.** "Step type" is an SDK class (`Agent`, `Checks`, `Script`, `ChangeSet`); `work_type` is a task's `feature`, `bug` or `chore`; a workflow type is a workflow class; a *stage* is a workflow stage. Check `docs/spec/05-domain-model.md` before you pick a term.

Why an owner-qualified name: `kind` and `type` were each used for a dozen different things in one codebase (a step's executor, a notification's type, a policy's class); the name has to tell which one without opening the file.

## The renames

| Was | Is | Where |
| --- | --- | --- |
| `StepKind` (`agent`, `shell`, `github`, `gate`, `notify`), `steps.kind`, `Stage(label, kind)`, `ManifestStage` kind, `step_defaults.<kind>.<field>`, `stepKindIcon`, scripts' `KINDS` | `StepExecutor`, `steps.executor`, `Stage(label, executor)`, `step_defaults.<executor>.<field>`, `stepExecutorIcon` | what runs a step: a Claude session, a command in the workspace, a GitHub call, a wait for a person, a notification. Not the step type (the SDK class): `ChangeSet` records `github`, `shell` and `gate` steps |
| `NotificationKind`, `notifications.kind`, `INFORMATIONAL_KINDS`, `HUMAN_ACTION_KINDS`, the inbox's `kind` filter and parameter | `NotificationType`, `notifications.notification_type`, `INFORMATIONAL_NOTIFICATION_TYPES`, `HUMAN_ACTION_NOTIFICATION_TYPES`, `notification_type` | `gate_waiting`, `prs_ready`, `run_failed`, ... |
| Inbox UI: `kind-icon.tsx`, `KindIcon`, `KindLine`, `KindChips`, `KindFilter`, `KindChoice`, `KIND_FILTERS`, `ofKind`, `countKinds` | `notification-type-icon.tsx`, `NotificationTypeIcon`, `NotificationTypeLine`, `NotificationTypeChips`, `NotificationTypeFilter`, `NotificationTypeChoice`, `NOTIFICATION_TYPE_FILTERS`, `ofNotificationType`, `countNotificationTypes` | the Inbox page and the Needs you cards |
| `OutputKind`, `run_outputs.kind`, `RunOutput.kind`, a step-protocol `output` event's `kind` | `OutputType`, `run_outputs.output_type`, `RunOutput.output_type`, `{"output": {"output_type": ...}}` | `change_set`, `deployment`, `tasks`, `proposal`, `project`; an output's key defaults to its `output_type` |
| `AuthorKind`, `task_messages.author_kind` | `AuthorType`, `task_messages.author_type` | `person`, `agent`, `fact` |
| `SessionActionKind`, `SessionAction.kind` | `SessionAction.action` (of `SessionActionType`) | `send`, `apply`, `edit`, `finish`, `commit`, `pause`, `cancel` |
| `pools.<name>.kind`, `PoolOut.kind`, pool tokens' `kind` and `kinds` | `pools.<name>.type`, `PoolType`, `pool_type`, `pool_types` | `local`, `docker` |
| `task_source.kind: github`, `TaskSourceConfig.kind` | `task_source.type: github` | `.fact/project.yaml`, the SDK schema |
| `SourceKind`, `TaskKey.kind` | `TaskKey.prefix` | `gh` or `fact`, a task key's prefix |
| auth policy `Kind`, `PASSES`, the route matrix's `Kind` | `PolicyType` | `public`, `webhook`, `runner`, ..., `project` |
| `ReviewEventKind`, `ReviewEvent.kind` | `ReviewEventType`, `ReviewEvent.review_event_type` | `merged`, `closed`, `approved`, `changes_requested`, `commented` |
| `CommentKind` | `CommentType` | `review`, `review_comment`, `comment` |
| `QUESTION_KIND`, `gate(kind, ...)`, `open_gate(kind, ...)` | `QUESTION_STAGE`, `gate(stage, ...)`, `open_gate(stage, ...)` | it is the gate's stage id |
| `events.record(kind=...)`, `event_topics` `kind` | `change_type` (of `ChangeType`), `topic_type` | the `/stream` hints and topics |
| `link_kind` (`project_dot_agents.py`) | `link_method` | symlink, junction or copy |
| UI unions: `task-status.ts`, `login.tsx`, `commands.ts`, `proposal.ts`, `transcript.ts`, `recent.ts`: `{kind: ...}` | `lineType`, `loginPhase`, `commandType`, `proposalRowType`, `itemType`, `itemType` | local to the file |
| `PanelKind`, `ChangeKind` (`headline.tsx`), `Kind` tuple in `work-summary.ts` | `PanelType`, `ChangeFormat`, `ToolLabel` | web |
| the Tasks view's `kind` filter (drafts, ideas), `TASK_KINDS`, `KIND_LABELS`, `?kind=` | removed: `planning_phase` went with drafts (below); ideas are a task state, `?state=idea` | the Tasks view's Status filter |
| drafts: `DRAFT_PREFIX`, `draft_number`, `is_draft`, `fact.api.drafts` (`create_draft`, `close_draft`, `reopen_draft`, `draft_run_ended`, `draft_not_started`), `POST /projects/{project}/drafts`, `DraftIn`, `DraftStarted`, `TaskFilter.draft`, `isDraftKey`, `fact:<project>/draft-<n>` | `SESSION_TASK_PREFIX`, `session_task_number`, `is_session_task`, `fact.api.planning_sessions` (`create_session_task`, `close_session_task`, `reopen_session_task`, `session_run_ended`, `session_not_started`), `POST /projects/{project}/planning-sessions`, `SessionIn`, `PlanningStarted`, `isSessionTaskKey`, `fact:<project>/plan-<n>`; the `draft` filter is gone | a planning session's *session task* (`docs/spec/05-domain-model.md`), not a renamed thing: it replaces the draft |
| Insights' `DayRuns.merged_by_fact`, `DayRuns.merged_after_review`, tokens `chart-merged-by-fact`, `chart-merged-after-review`, labels "Merged by fact", "Merged after human review" | `auto_merged`, `human_review`, `chart-auto-merged`, `chart-human-review`, "Auto merged", "Human review" | the merge buckets say how the change set merged, recorded on its change set output as `merge_review` (`fact.core.enums.MergeReview`: `auto_merged`, `human_review`; 8 Dec 2026), never a classify step's route or label; the SDK's `merged_by_fact` (a change set fact merged itself, approved or not) is another thing and stays |

Generated files (`api/openapi.json`, `web/src/api/schema.ts`, `web/src/api/limits.ts`, `sdk/api-snapshot.json`, `api/route-policies.json`) are regenerated, never edited by hand. A name not in the table follows the rule above.
