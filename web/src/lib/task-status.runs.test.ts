import { expect, test } from "vitest";

import { taskStatus, type StatusDetail } from "@/lib/task-status";
import { PR, ended, run, type Task } from "@/lib/task-status.fixtures";
import { task } from "@/test/fixtures";

const OPEN_PR = { ...PR, state: "open" } as const;
const PAUSED = { cause: "person", until: null, pool: "acme/linux", machine_id: null } as const;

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
    "paused run",
    task({ queue: "running", last_run: run({ status: "waiting", paused: PAUSED }) }),
    "Paused",
    { lineType: "text", text: "until a person resumes pool linux" },
  ],
  [
    "paused run already waiting on a review",
    task({
      queue: "running",
      last_run: run({ status: "waiting", waiting_for: "review", prs: [OPEN_PR], paused: PAUSED }),
    }),
    "In review",
    { lineType: "pr", pr: OPEN_PR },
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
    task({
      state: "needs_human",
      queue: "running",
      last_run: run({ trigger: "plan", chat_open: true }),
    }),
    "Needs you",
    { lineType: "text", text: "a chat is open on it" },
  ],
  [
    "held task whose chat was discarded: the hold's reason from before the chat",
    task({
      state: "needs_human",
      queue: "held",
      task_hold: "needs_human",
      failed_runs: 3,
      last_run: ended("stopped", { trigger: "plan", chat_open: false }),
      last_work_run: ended("failed"),
    }),
    "Needs you",
    { lineType: "text", text: "failed 3 times in a row" },
  ],
  [
    "held task whose chat was discarded, never run before it",
    task({
      state: "needs_human",
      queue: "held",
      task_hold: "needs_human",
      last_run: ended("stopped", { trigger: "plan", chat_open: false }),
    }),
    "Needs you",
    { lineType: "text", text: "a task for you" },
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
    "a deployment approval",
    task({ queue: "running", last_run: run({ status: "waiting", waiting_for: "deployment" }) }),
    "Needs you",
    { lineType: "text", text: "waiting for a deployment approval" },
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
