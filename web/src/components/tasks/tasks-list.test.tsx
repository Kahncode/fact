import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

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
  hold_detail: "waits on gh:acme/app#3",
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

function serve() {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json([FIRST, SECOND, BLOCKED, CHAINED, PLANNED]),
    ),
  );
}

async function row(title: string) {
  return (await screen.findByText(title)).closest("tr") as HTMLElement;
}

test("the queue lists what starts next in order, then what would join it, then what is held and why, then what is not ready", async () => {
  serve();
  renderWithRouter(<TasksQueue project="acme" />);

  const next = await screen.findByRole("table", { name: "Next up" });
  const rows = within(next).getAllByRole("row").slice(1);
  expect(rows.map((each) => each.textContent)).toEqual([
    expect.stringMatching(/^1gh:acme\/app#1.*First in line.*low→ high/),
    expect.stringMatching(/^2gh:acme\/app#4.*Second in line/),
    expect.stringMatching(/^3gh:acme\/app#5.*Chained task.*after#4/), // once #4 is done
  ]);
  expect(rows[2]).toHaveAttribute("data-optimistic", "true");
  const held = screen.getByRole("table", { name: "Held: Waits on a dependency" });
  expect(held).toHaveTextContent("waits on gh:acme/app#3"); // #3 is not ready: nothing starts it
  expect(held).not.toHaveTextContent("Chained task");
  expect(screen.getByRole("table", { name: "Planned" })).not.toBeVisible(); // folded
});

test("a click anywhere in a row opens fact's page of the task, and a row has no actions", async () => {
  serve();
  const { router } = renderWithRouter(<TasksQueue project="acme" />);

  fireEvent.click(within(await row("Blocked task")).getByText("blocked"));
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/acme/tasks/${encodeURIComponent("gh:acme/app#2")}`);

  expect(within(await row("Planned task")).queryByRole("button")).toBeNull();
});
