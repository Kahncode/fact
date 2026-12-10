import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { AllTasks } from "@/components/tasks/tasks-all";
import { TasksQueue } from "@/components/tasks/tasks-list";
import { task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// As the API lists them: the queue in start order, then held, then not ready.
const SECOND = task({ key: "gh:acme/app#4", id: "4", title: "Second in line", position: 2 });
const FIRST = task({ title: "First in line", priority: "low", effective_priority: "high" });
const BLOCKED = task({
  key: "gh:acme/app#2",
  id: "2",
  title: "Blocked task",
  state: "blocked",
  blocked_by: ["gh:acme/app#3"],
  queue: "held",
  position: null,
  hold: "dependency",
  task_hold: "dependency",
  hold_detail: "waits on gh:acme/app#3",
  waiting_on: ["gh:acme/app#3", "gh:acme/docs#12"],
});
const CHAINED = task({
  key: "gh:acme/app#5",
  id: "5",
  title: "Chained task",
  state: "blocked",
  blocked_by: ["gh:acme/app#4"],
  queue: "held",
  position: null,
  hold: "dependency",
  hold_detail: "waits on gh:acme/app#4",
  waiting_on: ["gh:acme/app#4"],
});
const HELD = task({
  key: "gh:acme/app#6",
  id: "6",
  title: "Held for a person",
  state: "needs_human",
  queue: "held",
  position: null,
  hold: "needs_human",
  task_hold: "needs_human",
  hold_detail: "carries `fact:needs-human`: Reschedule it",
});
const PLANNED = task({
  key: "gh:acme/app#3",
  id: "3",
  title: "Planned task",
  state: "planned",
  labels: ["fact:planned"],
  queue: "not_ready",
  position: null,
});

const IDLE_SCHEDULED = task({
  key: "fact:acme/nightly",
  id: "nightly",
  title: "Nightly bump",
  url: null,
  labels: [],
  state: "planned",
  queue: "not_ready",
  position: null,
  schedule: {
    cron: "0 3 * * *",
    next_fire: "2030-01-01T03:00:00Z",
    next_fire_from: "temporal",
    file: ".fact/schedules/nightly.yaml",
    file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/nightly.yaml",
  },
});

function serve() {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json([FIRST, SECOND, BLOCKED, CHAINED, HELD, PLANNED, IDLE_SCHEDULED]),
    ),
  );
}

async function row(title: string) {
  return (await screen.findByText(title)).closest("tr") as HTMLElement;
}

test("the queue lists what starts next in order, then what would join it, then what is held, and no table of tasks not marked ready", async () => {
  serve();
  renderWithRouter(<TasksQueue project="acme" />);

  const next = await screen.findByRole("table", { name: "Next up" });
  const rows = within(next).getAllByRole("row").slice(1);
  expect(rows.map((each) => each.textContent)).toEqual([
    expect.stringMatching(/^1gh:acme\/app#1.*First in line.*Ready#1 in queue.*low→ high/),
    expect.stringMatching(/^2gh:acme\/app#4.*Second in line.*Ready#2 in queue/),
    expect.stringMatching(/^3gh:acme\/app#5.*Chained task.*Readyafter#4/), // once #4 is done
  ]);
  expect(rows[2]).toHaveAttribute("data-optimistic", "true");
  // a task not marked ready, and a scheduled one between fires, are for All tasks and Scheduled
  expect(screen.queryByRole("table", { name: "Planned" })).toBeNull();
  expect(screen.queryByText("Planned task")).toBeNull();
  expect(screen.queryByText("Nightly bump")).toBeNull();
});

test("held tasks share one table, a heading row per hold, each waited-on task a short link with its status", async () => {
  serve();
  const { router } = renderWithRouter(<TasksQueue project="acme" />);

  const held = await screen.findByRole("table", { name: "Held" });
  const rows = within(held).getAllByRole("row").slice(1);
  expect(rows.map((each) => each.dataset.group ?? each.dataset.task)).toEqual([
    "Needs you",
    "gh:acme/app#6",
    "Waiting on other tasks",
    "gh:acme/app#2", // #5 joins Next up instead
  ]);
  expect(rows[1]).toHaveTextContent("Needs youa task for you");
  expect(held).not.toHaveTextContent("carries"); // no sentence from the API
  const waitsOn = await row("Blocked task");
  expect(waitsOn).toHaveTextContent("Ready#3docs#12"); // a hold is a ready task's detail; another repository keeps its name
  const planned = within(waitsOn).getByRole("link", { name: "#3" });
  expect(planned.closest("[data-waits-on]")).toContainElement(
    within(waitsOn).getByLabelText("Planned"),
  );

  fireEvent.click(planned);
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/acme/tasks/${encodeURIComponent("gh:acme/app#3")}`);
});

test("a planned task says which tasks wait on it, in All tasks", async () => {
  serve();
  server.use(
    http.get("/api/v1/projects/{project}/tracker", ({ response }) =>
      response(200).json({
        task_source_type: "github",
        tasks_url: "https://github.com/acme/app/issues",
        search_url: "https://github.com/acme/app/issues",
      }),
    ),
  );
  renderWithRouter(
    <AllTasks project="acme" search={{ view: "all" }} onSearchChange={() => undefined} />,
  );

  const planned = await row("Planned task");
  expect(planned).toHaveTextContent("Plannedblocks#2");
  expect(within(planned).getByRole("link", { name: "#2" })).toBeInTheDocument();
});

test("a click anywhere in a row opens fact's page of the task, and a row has no actions", async () => {
  serve();
  const { router } = renderWithRouter(<TasksQueue project="acme" />);

  fireEvent.click(within(await row("Blocked task")).getByText("feature · standard"));
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/acme/tasks/${encodeURIComponent("gh:acme/app#2")}`);

  expect(within(await row("Held for a person")).queryByRole("button")).toBeNull();
});

test("a project-wide hold points at the banner, a task waiting for a busy runner's slot does not", async () => {
  const waiting = task({ hold: "runners", hold_detail: "no runner free" });
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([waiting])),
  );
  const { unmount } = renderWithRouter(<TasksQueue project="acme" />);
  await screen.findByRole("table", { name: "Next up" });
  expect(screen.queryByText(/The banner at the top of the page says why/)).toBeNull(); // it is simply next
  unmount();

  const paused = task({ hold: "paused", hold_detail: "the project is paused" });
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([paused])),
  );
  renderWithRouter(<TasksQueue project="acme" />);
  expect(await screen.findByText(/The banner at the top of the page says why/)).toHaveTextContent(
    "Its tasks are held",
  );
});
