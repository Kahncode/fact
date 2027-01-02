import { expect, test } from "vitest";

import { inFlightQuery } from "@/components/home/home-data";
import {
  CHATS,
  HISTORY,
  COUNT,
  INSIGHTS,
  LIST,
  OTHER_RUN,
  RUN,
  hint,
  page,
  pass,
  runHint,
  setUpStream,
} from "@/lib/live-updates.fixtures";
import { WINDOW_MS } from "@/lib/refresh-times";

// Which of a page's queries each hint makes stale (docs/spec/ui.md, How fresh a page is).

setUpStream();

test("a scorer's own task tells the scorers which are held, no other Improve read", async () => {
  const improve = (...rest: string[]) => ({ key: ["runs", "improve", "demo", ...rest] });
  const { reads } = await page([
    improve("scorers"),
    improve("scorers", "judge"),
    improve("scorers", "judge", "weeks", "quality"),
    improve("benchmarks"),
  ]);

  hint({ type: "task", id: "gh:acme/app#1" });
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([0, 0, 0, 0]);
  hint({ type: "task", id: "fact:demo/scorer-judge" });
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([1, 1, 0, 0]);
});

test("a step hint reads its run and what counts or lists chats, no other run nor list", async () => {
  const { reads } = await page([RUN, CHATS, COUNT, OTHER_RUN, LIST, INSIGHTS]);

  hint({ type: "step", id: "s1", run: "r1" });
  await pass(WINDOW_MS.list);

  expect(reads()).toEqual([1, 1, 1, 0, 0, 0]);
});

test("a message recorded shows in its open chat within 2 seconds: planning, a gate's chat", async () => {
  const { reads } = await page([
    { key: ["runs", "conversation", "r1"] },
    { key: ["runs", "session", "r1"] },
    { key: ["runs", "chat-requests", "r1"] },
    { key: ["runs", "gate-chat", "gated", "g-1"], data: { run_id: "r1", running: true } },
    { key: ["runs", "gate-chat", "gated", "g-2"], data: { run_id: null, running: false } }, // it may just have started
    { key: ["runs", "gate-chat", "gated", "g-3"], data: { run_id: "r9", running: true } },
    { key: ["runs", "conversation", "r9"] },
    RUN, // the chat's own run: its state shows with the chat
  ]);

  runHint("r1");
  await pass(2_000);

  expect(reads()).toEqual([1, 1, 1, 1, 1, 0, 0, 1]);
});

test("a run or task hint of its project reads a chat on results again, another project's does not", async () => {
  const { reads } = await page([
    { key: ["runs", "results-chat", "demo", "experiment", "shorter"] },
    { key: ["runs", "results-chat", "demo", "fact:demo/chat-1"] },
  ]);

  runHint("r1", "other");
  hint({ type: "task", id: "gh:acme/app#1", project: "other" });
  hint({ type: "step", id: "s1", run: "r1" });
  await pass(2_000);
  expect(reads()).toEqual([0, 0]);

  runHint("r1");
  await pass(2_000);
  expect(reads()).toEqual([1, 1]);

  hint({ type: "task", id: "gh:acme/app#1" });
  await pass(2_000);
  expect(reads()).toEqual([2, 2]);
});

test("a run hint reads the open task's page only for a run of that task, and no other project's lists", async () => {
  const one = { key: "gh:o/r#1", last_run: { id: "r1" }, runs: [{ id: "r1" }] };
  const tasks = [one, { key: "gh:o/r#2", last_run: { id: "r2" } }];
  const { reads } = await page([
    { key: ["tasks", "demo", "one", "gh:o/r#1"], data: one },
    { key: ["tasks", "demo", "first", {}, 5], data: { tasks, total: 2 } },
    { key: ["tasks", "other", "scheduled"], data: [] },
  ]);

  runHint("r2");
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([0, 1, 0]);

  runHint("r1");
  await pass(WINDOW_MS.open);
  expect(reads()).toEqual([1, 1, 0]);
});

test.each(["run", "notification"] as const)(
  "a %s hint reads no list of projects and no project's own",
  async (type) => {
    const { reads } = await page([{ key: ["projects"], data: [] }, { key: ["projects", "demo"] }]);

    hint({ type, id: "1", run: "r1" });
    await pass(WINDOW_MS.list);

    expect(reads()).toEqual([0, 0]);
  },
);

test("a notification's hint reads Home's Running and Paused, which leave out what waits on a person", async () => {
  const { reads } = await page([
    { key: inFlightQuery("demo", "running").queryKey },
    { key: inFlightQuery("demo", "paused").queryKey },
    { key: inFlightQuery("other", "running").queryKey },
    { key: ["tasks", "demo", "first", { queue_group: "next" }, 5] },
    { key: ["runs", "list", "demo"], data: [] },
  ]);

  hint({ type: "notification", id: "7", project: "demo" });
  await pass(WINDOW_MS.list);

  expect(reads()).toEqual([1, 1, 0, 0, 0]);
});

test("a task's hint reads Home's rows that need a person, which its priority orders, not another project's", async () => {
  const { reads } = await page([
    { key: ["notifications", "asks", null, 5] },
    { key: ["notifications", "asks", "demo", 5] },
    { key: ["notifications", "asks", "other", 5] },
  ]);

  hint({ type: "task", id: "gh:o/r#1" });
  await pass(WINDOW_MS.count);

  expect(reads()).toEqual([1, 1, 0]);
});

test("a task's hint reads the lists of tasks and chats, and its own page alone", async () => {
  const { reads } = await page([
    { key: ["tasks", "demo", "list"], data: [] },
    { key: ["tasks", "demo", "one", "gh:O/r#1"] },
    CHATS,
    HISTORY,
    { key: ["tasks", "demo", "one", "gh:o/r#2"] },
    RUN,
  ]);

  hint({ type: "task", id: "gh:o/r#1" });
  await pass(WINDOW_MS.list);

  expect(reads()).toEqual([1, 1, 1, 1, 0, 0]);
});

test("a chat that ends or goes on shows in the history by its run's hint, its steps read none", async () => {
  const { reads } = await page([HISTORY]);

  hint({ type: "step", id: "s1", run: "r1" });
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([0]);

  runHint("r1");
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([1]);
});
