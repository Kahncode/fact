import { expect, test } from "vitest";

import { taskStatus, type StatusDetail } from "@/lib/task-status";
import { PR, run, type Task } from "@/lib/task-status.fixtures";
import { task } from "@/test/fixtures";

// A task with a run going: the state its run is in, and the detail line from the run.
test.each<[string, Task, string, StatusDetail | undefined]>([
  [
    "queued run",
    task({ queue: "running", last_run: run({ status: "queued" }) }),
    "Running",
    { lineType: "text", text: "starting" },
  ],
  [
    "running run",
    task({
      queue: "running",
      last_run: run({ stage: { id: "implement", label: "Implementing", status: "running" } }),
    }),
    "Running",
    { lineType: "text", text: "implementing" },
  ],
  [
    "planning run",
    task({ queue: "running", last_run: run({ status: "waiting", trigger: "plan" }) }),
    "Planning",
    undefined,
  ],
  [
    "planning run, on the task's page (no queue place)",
    task({ state: "idea", queue: null, last_run: run({ trigger: "plan" }) }),
    "Planning",
    undefined,
  ],
  [
    "planning run on a held task: a chat never releases the hold",
    task({ state: "needs_human", queue: "running", last_run: run({ trigger: "plan" }) }),
    "Needs you",
    { lineType: "text", text: "a chat is open on it" },
  ],
  [
    "at a gate",
    task({ queue: "running", last_run: run({ status: "waiting", waiting_for: "gate" }) }),
    "Needs you",
    { lineType: "text", text: "waiting for you" },
  ],
  [
    "review",
    task({
      queue: "running",
      last_run: run({ status: "waiting", waiting_for: "review", prs: [{ ...PR, state: "open" }] }),
    }),
    "In review",
    { lineType: "pr", pr: { ...PR, state: "open" } },
  ],
  [
    "CI",
    task({
      queue: "running",
      last_run: run({ waiting_for: "ci", prs: [{ ...PR, state: "open" }] }),
    }),
    "Running",
    { lineType: "pr", pr: { ...PR, state: "open" } },
  ],
])("%s", (_case, input, label, detail) => {
  const status = taskStatus(input);
  expect([status.label, status.detail]).toEqual([label, detail]);
});

test("a run going on links its status to the run", () => {
  const waiting = taskStatus(
    task({ queue: "running", last_run: run({ id: "r9", status: "waiting", waiting_for: "gate" }) }),
  );
  expect(waiting).toMatchObject({ label: "Needs you", runId: "r9" });
});
