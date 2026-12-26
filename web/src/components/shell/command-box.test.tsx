import { fireEvent, screen } from "@testing-library/react";
import { beforeEach, expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { useRunActions } from "@/components/run/use-run-actions";
import { CommandBox } from "@/components/shell/command-box";
import { useTaskPageActions } from "@/components/tasks/use-task-page-actions";
import { useRunNow } from "@/components/tasks/use-run-now";
import { remember } from "@/lib/recent";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const TASK: Schemas["SearchTask"] = {
  key: "gh:acme/app#12",
  title: "Search box",
  project: "acme",
  state: "ready",
  updated_at: null,
  can_start: true,
};

beforeEach(() => {
  localStorage.clear();
});

test("typing a task key finds the task, and Enter opens its page rather than starting a run", async () => {
  const queries: string[] = [];
  server.use(
    http.get("/api/v1/search", ({ query, response }) => {
      queries.push(query.get("q") ?? "");
      return response(200).json({ projects: [], tasks: [TASK], runs: [] });
    }),
    http.get("/api/v1/projects", ({ response }) => response(200).json([])),
  );
  const { router } = renderWithRouter(<CommandBox />);
  const box = await screen.findByRole("combobox", { name: "Search" });

  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: "#12" } });

  const option = await screen.findByRole("option", { name: /Tasks\s*gh:acme\/app#12/ });
  expect(option).toHaveTextContent("Search box");
  expect(screen.queryByRole("option", { name: /Start a run/ })).toBeNull();
  expect(queries).toEqual(["#12"]);

  fireEvent.keyDown(box, { key: "Enter" });
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/acme/tasks/${encodeURIComponent(TASK.key)}`);
});

test("Enter right after typing never chooses from the previous text's results", async () => {
  const ONE = { ...TASK, key: "gh:acme/app#1", title: "First" };
  server.use(
    http.get("/api/v1/search", ({ query, response }) =>
      response(200).json({
        projects: [],
        tasks: query.get("q") === "#1" ? [ONE] : [TASK],
        runs: [],
      }),
    ),
    http.get("/api/v1/projects", ({ response }) => response(200).json([])),
  );
  const { router } = renderWithRouter(<CommandBox />);
  const box = await screen.findByRole("combobox", { name: "Search" });
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: "#1" } });
  await screen.findByRole("option", { name: /Tasks\s*gh:acme\/app#1(?!\d)/ });
  const before = router.state.location.pathname;

  fireEvent.change(box, { target: { value: "#12" } });
  expect(screen.queryByRole("option", { name: /gh:acme\/app#1(?!\d)/ })).toBeNull();
  fireEvent.keyDown(box, { key: "Enter" });

  expect(router.state.location.pathname).toBe(before);
  expect(box).toHaveValue("#12");
  await screen.findByRole("option", { name: /Tasks\s*gh:acme\/app#12/ });
});

test("Ctrl+K focuses the box from anywhere, and it lists the actions before any text", async () => {
  renderWithRouter(<CommandBox />);
  const box = await screen.findByRole("combobox", { name: "Search" });

  fireEvent.keyDown(document.body, { key: "k", ctrlKey: true });

  expect(box).toHaveFocus();
  expect(screen.getByRole("option", { name: /Go to Projects/ })).toBeVisible();
});

test("a closed task found is listed after the open one, marked closed", async () => {
  const closed = { ...TASK, key: "gh:acme/app#3", title: "Old box", state: "closed" as const };
  server.use(
    http.get("/api/v1/search", ({ response }) =>
      response(200).json({
        projects: [],
        tasks: [TASK, { ...closed, can_start: false }],
        runs: [],
      }),
    ),
    http.get("/api/v1/projects", ({ response }) => response(200).json([])),
  );
  renderWithRouter(<CommandBox />);
  const box = await screen.findByRole("combobox", { name: "Search" });
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: "box" } });

  await screen.findByRole("option", { name: /gh:acme\/app#3/ });
  const tasks = screen
    .getAllByRole("option")
    .map((option) => option.textContent)
    .filter((text) => /^(Tasks)?gh:/.test(text));
  expect(tasks).toEqual([
    expect.stringMatching(/#12.*acme · Ready$/),
    expect.stringMatching(/#3.*acme · Closed$/),
  ]);
});

test("the empty box lists the tasks and runs opened last, newest first", async () => {
  remember({ itemType: "task", project: "acme", key: "gh:acme/app#7", title: "Older task" });
  remember({ itemType: "run", project: "acme", id: "r-42", taskKey: "gh:acme/app#9" });
  const { router } = renderWithRouter(<CommandBox />);
  const box = await screen.findByRole("combobox", { name: "Search" });
  fireEvent.focus(box);

  const options = screen.getAllByRole("option");
  expect(options[0]).toHaveTextContent(/Recent\s*r-42.*acme · run/);
  expect(options[1]).toHaveTextContent(/gh:acme\/app#7.*Older task.*acme · task/);

  fireEvent.keyDown(box, { key: "Enter" });
  await expect.poll(() => router.state.location.pathname).toBe("/projects/acme/runs/r-42");
});

test("on a task's page the box offers neither Run now nor Mark ready", async () => {
  const task = {
    key: TASK.key,
    title: TASK.title,
    state: "planned",
    labels: ["fact:planned"],
    blocked_by: [],
    runs: [],
    url: null,
  } as unknown as Schemas["TaskDetail"];
  renderWithRouter(
    <>
      <CommandBox />
      <PageActions task={task} />
    </>,
  );
  const box = await screen.findByRole("combobox", { name: "Search" });
  fireEvent.focus(box);

  expect(screen.getByRole("button", { name: "Mark ready" })).toBeVisible();
  expect(screen.queryByRole("option", { name: /Run now|Mark ready/ })).toBeNull();
});

/** A task page's actions, with the page's Run now. */
function PageActions({ task }: { task: Schemas["TaskDetail"] }) {
  const runNow = useRunNow("acme", task);
  const { actions, more } = useTaskPageActions({
    project: "acme",
    task,
    runNow,
    onDrop: () => undefined,
  });
  return (
    <>
      {actions}
      {more}
    </>
  );
}

/** The run page's actions: its buttons over what they open. */
function RunActions({ run }: { run: Parameters<typeof useRunActions>[0] }) {
  const { actions, more, panel } = useRunActions(run, "demo");
  return (
    <>
      {actions}
      {more}
      {panel}
    </>
  );
}

test("on a running run's page the box offers Add instruction but never Stop", async () => {
  renderWithRouter(
    <>
      <CommandBox />
      <RunActions run={runDetail({ id: "r1", status: "running" })} />
    </>,
  );
  const box = await screen.findByRole("combobox", { name: "Search" });
  fireEvent.focus(box);
  expect(screen.queryByRole("option", { name: /Stop/ })).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: /Actions\s*Add instruction/ }));

  expect(await screen.findByRole("form", { name: /instruction/i })).toBeVisible();
});
