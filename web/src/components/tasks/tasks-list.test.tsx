import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { TasksQueue } from "@/components/tasks/tasks-list";
import { manyTasks, serveQueue } from "@/components/tasks/tasks-list.fixtures";
import { run } from "@/lib/task-status.fixtures";
import { task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { stubScrolling } from "@/test/scrolling";

// As the API lists them: the queue in start order, then held, then not ready.
const SECOND = task({ key: "gh:acme/app#4", id: "4", title: "Second in line", position: 2 });
const FIRST = task({ title: "First in line", priority: "high" });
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
  related: [{ key: "gh:acme/app#3", shown_state: "planned" }],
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
  optimistic_position: 3,
  after: ["gh:acme/app#4"],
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
function serve() {
  return serveQueue({ next: [FIRST, SECOND, CHAINED], needs_you: [HELD], waiting: [BLOCKED] });
}

async function row(title: string) {
  return (await screen.findByText(title)).closest("tr") as HTMLElement;
}

test("the queue lists what starts next in order, then what would join it", async () => {
  serve();
  renderWithRouter(<TasksQueue project="acme" />);

  const next = await screen.findByRole("table", { name: "Next up" });
  const rows = within(next).getAllByRole("row").slice(1);
  expect(rows.map((each) => each.textContent)).toEqual([
    expect.stringMatching(/^1gh:acme\/app#1.*First in line.*Ready#1 in queue.*high/),
    expect.stringMatching(/^2gh:acme\/app#4.*Second in line.*Ready#2 in queue/),
    expect.stringMatching(/^3gh:acme\/app#5.*Chained task.*Readyafter#4/), // once #4 is done
  ]);
  expect(rows[2]).toHaveAttribute("data-optimistic", "true");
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
    "gh:acme/app#2",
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

test.each([
  { count: 4, links: ["#11", "#12", "#13", "#14"], more: null },
  { count: 14, links: ["#11", "#12", "#13"], more: "+11 more" },
])(
  "a task waiting on $count others names $links.length of them",
  async ({ count, links, more }) => {
    const keys = manyTasks(count, 11).map((each) => each.key);
    serveQueue({ waiting: [{ ...BLOCKED, blocked_by: keys, waiting_on: keys }] });
    renderWithRouter(<TasksQueue project="acme" />);

    const waitsOn = await row("Blocked task");
    const named = within(waitsOn).getAllByRole("link", { name: /^#\d+$/ });
    expect(named.map((link) => link.textContent)).toEqual(links);
    if (more === null) {
      expect(within(waitsOn).queryByText(/more$/)).toBeNull();
      return;
    }
    // the tooltip holds the rest
    fireEvent.focus(within(waitsOn).getByText(more));
    const rest = await screen.findByRole("tooltip");
    expect(rest).toHaveTextContent("#14");
    expect(rest).toHaveTextContent("#24");
    expect(rest).not.toHaveTextContent("#13");
  },
);

test("a click anywhere in a row opens fact's page of the task, and a row has no actions", async () => {
  serve();
  const { router } = renderWithRouter(<TasksQueue project="acme" />);

  fireEvent.click(within(await row("Blocked task")).getByText("feature · standard"));
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/acme/tasks/${encodeURIComponent("gh:acme/app#2")}`);

  expect(within(await row("Held for a person")).queryByRole("button")).toBeNull();
});

test("paused runs' tasks are a group of their own, and a group with no task is not there", async () => {
  const paused = { cause: "no_runner", until: null, pool: null, machine_id: null } as const;
  const last_run = { ...run({ status: "waiting" }), paused };
  serveQueue({ paused: [task({ title: "Stopped", queue: "running", position: null, last_run })] });
  renderWithRouter(<TasksQueue project="acme" />);

  const table = await screen.findByRole("table", { name: "Paused" });
  expect(await within(table).findByText("no runner is connected")).toBeVisible();
  expect(screen.getAllByRole("heading").map((each) => each.textContent)).toEqual(["Paused 1"]);
});

test("open tasks of which none is queued leave the queue empty", async () => {
  serveQueue({}, { open_tasks: 3 });
  renderWithRouter(<TasksQueue project="acme" />);
  expect(await screen.findByText("The queue is empty")).toBeVisible();
  expect(screen.queryByRole("heading")).toBeNull();
});

test("a project-wide hold points at the banner", async () => {
  serveQueue({ next: [task({ hold: "paused" })] }, { hold: "paused" });
  renderWithRouter(<TasksQueue project="acme" />);
  expect(await screen.findByText(/The banner at the top of the page says why/)).toHaveTextContent(
    "The project's tasks are held",
  );
});

test("Next up loads its next page as its end scrolls into view; past the numbered tasks a ready one has no number", async () => {
  const scroll = stubScrolling();
  const past = manyTasks(5, 27);
  const asked = serveQueue({
    next: [...manyTasks(26).map((t, at) => ({ ...t, position: at + 1 })), ...past],
  });
  renderWithRouter(<TasksQueue project="acme" />);

  const unnumbered = await row("Task 27");
  expect(unnumbered).toHaveTextContent(/^gh:acme\/app#27.*Readyin queue/);
  expect(asked).toEqual(["next 0"]);
  scroll();
  expect(await screen.findByText("Task 31")).toBeInTheDocument();
  expect(asked).toEqual(["next 0", "next 30"]);
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
});

test("a held group says how many tasks it has and loads its own next page", async () => {
  const held = { queue: "held", task_hold: "dependency" } as const;
  const asked = serveQueue({ needs_you: [HELD], waiting: manyTasks(32, 41, held) });
  renderWithRouter(<TasksQueue project="acme" />);

  const table = await screen.findByRole("table", { name: "Held" });
  await within(table).findByText("Task 41");
  expect(table).toHaveTextContent("Waiting on other tasks · 32");
  fireEvent.click(within(table).getByRole("button", { name: "Load more" }));
  expect(await within(table).findByText("Task 72")).toBeInTheDocument();
  expect(asked.sort()).toEqual(["needs_you 0", "waiting 0", "waiting 30"]);
});
