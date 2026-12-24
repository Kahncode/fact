import { screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TasksPage } from "@/routes/tasks";
import { task, taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A new project's first sync (docs/spec/ui-tasks.md, Tasks): every view says its tasks are being read, in place of
// its empty state, until the sync service has read them; then the tab updates without a reload.

const READING = "Reading tasks from GitHub…";

function project(firstSync: boolean): Schemas["ProjectDetail"] {
  return {
    id: 1,
    name: "acme",
    home_repo: "acme/app",
    repositories: [],
    status: "active",
    paused: false,
    visibility: "private",
    access: "write",
    open_runs: 0,
    quiet: false,
    first_sync_requested: firstSync,
    starved: false,
    held: [],
    settings_lines: {},
  };
}

function serve(state: { reading: boolean; tasks: Schemas["TaskOut"][] }) {
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) =>
      response(200).json(project(state.reading)),
    ),
    http.get("/api/v1/projects/{project}/task-queue", ({ response }) =>
      response(200).json({
        groups: state.tasks.length > 0 ? [{ group: "next", count: state.tasks.length }] : [],
        optimistic: 0,
        open_tasks: state.tasks.length,
      }),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage(state.tasks)),
    ),
  );
}

test.each([
  { view: undefined, empty: "No open tasks" },
  { view: "scheduled" as const, empty: "No scheduled tasks" },
  { view: "all" as const, empty: "No open task matches." },
])(
  "while the first sync runs, the $view view says so in place of its empty state",
  async ({ view, empty }) => {
    serve({ reading: true, tasks: [] });
    renderWithRouter(
      <TasksPage project="acme" search={{ view }} onSearchChange={() => undefined} />,
    );

    expect(await screen.findByText(READING)).toBeInTheDocument();
    expect(screen.queryByText(empty)).not.toBeInTheDocument();
  },
);

test("once the first sync ends the note goes and the tasks it read show, without a reload", async () => {
  const state = { reading: true, tasks: [] as Schemas["TaskOut"][] };
  serve(state);
  const { client } = renderWithRouter(
    <TasksPage project="acme" search={{}} onSearchChange={() => undefined} />,
  );
  await screen.findByText(READING);

  state.reading = false;
  state.tasks = [task({ title: "Read at last" })];
  await client.invalidateQueries({ queryKey: ["projects"] }); // the project's hint on the stream

  expect(await screen.findByText("Read at last")).toBeInTheDocument();
  await waitFor(() => {
    expect(screen.queryByText(READING)).not.toBeInTheDocument();
  });
});

test("a project whose tasks are not being read never says so", async () => {
  serve({ reading: false, tasks: [] });
  renderWithRouter(<TasksPage project="acme" search={{}} onSearchChange={() => undefined} />);

  expect(await screen.findByText("No open tasks")).toBeInTheDocument();
  expect(screen.queryByText(READING)).not.toBeInTheDocument();
});
