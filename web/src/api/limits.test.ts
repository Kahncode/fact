import { expect, test } from "vitest";

import { LIMITS } from "@/api/limits";

// Every request field the API limits (`maxLength` in api/openapi.json, generated into `LIMITS`; `pnpm gen:api:check`
// keeps it current) is either a UI field showing that limit (DESIGN.md, Components: Field, Limit) or listed here as one
// no person types. A new limited field fails this test until it is one or the other.

/** The source files whose field uses `LIMITS.<schema>.<field>`. */
const TYPED: Record<string, string[]> = {
  "ApiTokenCreate.name": ["/src/components/account/create-api-token.tsx"],
  "BenchmarkAdd.body": ["/src/components/improve/add-benchmark.tsx"],
  "BenchmarkAdd.task_key": ["/src/components/improve/add-benchmark.tsx"],
  "BenchmarkAdd.title": ["/src/components/improve/add-benchmark.tsx"],
  "DropIn.note": ["/src/components/tasks/drop-task.tsx"],
  "EditIn.message": ["/src/components/plan/edit-parts.tsx"],
  "ExperimentRunIn.task_key": ["/src/components/improve/run-on-task.tsx"],
  "GateAnswerIn.note": ["/src/lib/gate-note.ts"],
  "GateChatIn.message": ["/src/components/gate-chat/gate-chat-start.tsx"],
  "InstructionIn.text": ["/src/components/run/run-actions.tsx"],
  "InvitationIn.email": ["/src/components/admin/admin-invite.tsx"],
  "KillSwitchIn.reason": ["/src/components/admin/admin-danger-zone.tsx"],
  "MessageIn.text": ["/src/components/plan/session-view.tsx"],
  "PlanIn.message": [
    "/src/components/plan/planning-parts.tsx",
    "/src/components/plan/task-first-message.tsx",
  ],
  "PauseIn.reason": ["/src/components/runners/pool-card.tsx"],
  "PoolTokenRename.name": ["/src/components/runners/runner-command.tsx"],
  "ProjectCreate.name": ["/src/components/projects/new-project.tsx"],
  "ReleaseIn.instructions": ["/src/components/needs-you/held.tsx"],
  // Run now, and a message continuing an AI edit (its run's instructions)
  "RunStart.instructions": [
    "/src/components/tasks/run-now-form.tsx",
    "/src/components/plan/edit-parts.tsx",
  ],
  "ResultsChatIn.message": ["/src/components/results-chat/results-ended.tsx"],
  "SessionIn.message": ["/src/routes/plan-new.tsx"],
  "StopIn.reason": ["/src/components/run/run-actions.tsx"],
};

/** Limited fields no person types in the UI: picked, fixed, or sent by a runner, the worker or the service. */
const NOT_TYPED = new Set([
  "BaseTokenIn.repository", // a runner's
  "BenchmarkRunAsk.task_key", // the Benchmarks view's own
  "ChatPrepareIn.task_key", // the draft's own
  "Closing.reason", // the worker's
  "CommandsReport.harness", // the worker's
  "CommandsReport.repository",
  "ComparisonAsk.experiment", // picked from the project's experiments
  "ExperimentRunIn.pool", // picked from the project's runner pools
  "ExperimentRunIn.variant", // picked from the experiment's variants
  "ExposureIn.stage", // the worker's
  "ExposureIn.variant",
  "GitHubJobCancelIn.repository", // a runner's
  "GitHubJobDispatchIn.ref",
  "GitHubJobDispatchIn.repository",
  "GitHubJobDispatchIn.workflow",
  "GitHubJobFindIn.repository",
  "GitHubJobFindIn.workflow",
  "NotificationCreate.dedupe_key", // the worker's
  "NotificationCreate.step_id", // the worker's
  "NotificationCreate.title",
  "PoolTokenCreate.name", // the panel's own "Runner <n>", renamed after
  "ProjectCreate.home", // picked from the repositories the App reaches
  "RecordedMessageIn.author", // the worker's
  "RecordedMessageIn.stage_id",
  "RefusalResolve.dedupe_key", // the worker's
  "ReportedNeeds.version", // a runner's, with the version it loaded
  "RouteHoldsRelease.build_id", // a runner's
  "RouteHoldsRelease.fact_version",
  "RunStart.restart_of", // fact's own restarts
  "RunTokenIn.project", // a runner's
  "RunTokenIn.workflow_id",
  "RunUpdate.config_version", // the worker's
  "RunUpdate.fact_version",
  "RunUpdate.home_sha",
  "RunUpdate.worker_version",
  "RunnerConfigurationErrorIn.file", // where the workflow's code raised it
  "RunnerConfigurationErrorIn.home_sha", // the home's commit holding that file
  "RunnerConfigurationErrorIn.machine", // a runner's
  "RunnerConfigurationErrorIn.reason",
  "RunnerConfigurationErrorIn.stage_id",
  "RunnerHeartbeatIn.machine_id", // a runner's
  "RunnerRefusal.dedupe_key", // a runner's
  "RunnerRefusal.title",
  "RunnerResolve.dedupe_key", // a runner's
  "StepCreate.machine_id", // the worker's
  "StepCreate.name",
  "StepCreate.provider",
  "StepUpdate.harness_version", // the worker's
  "StepUpdate.served_model",
  "VersionRepositories-Input.config_version", // a runner's, with the version it loaded
  "DeviceIn.browser", // the browser makes it
  "ViewIn.browser",
  "ViewIn.chat_run_id", // the open chat's run
  "fact__api__run_schemas__OutputIn.state", // the worker's
  "MessageIn.choice", // the model picker's pick, never typed
  "PlanIn.choice",
  "GateChatIn.choice",
  "ResultsChatIn.choice",
  "ResultsChatIn.name", // the page's own comparison, experiment or benchmark
  "SessionIn.choice",
]);

const SOURCES = import.meta.glob<string>(["/src/**/*.{ts,tsx}", "!/src/**/*.test.{ts,tsx}"], {
  query: "?raw",
  import: "default",
  eager: true,
});

const LIMITED = Object.entries(LIMITS).flatMap(([schema, fields]) =>
  Object.keys(fields).map((field) => `${schema}.${field}`),
);

test("every limited request field is a UI field with its limit, or one no person types", () => {
  expect([...Object.keys(TYPED), ...NOT_TYPED].sort()).toEqual([...LIMITED].sort());
});

test.each(Object.entries(TYPED))("%s: its field takes the generated limit", (field, files) => {
  for (const file of files) {
    expect(SOURCES[file], file).toContain(`LIMITS.${field}`);
  }
});
