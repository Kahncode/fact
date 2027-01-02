import { act, screen, within } from "@testing-library/react";
import { expect, onTestFinished, test, vi } from "vitest";

import { ProjectHomeView } from "@/components/home/home";
import { going, seed, seedInbox, seedTasks } from "@/components/home/home.fixtures";
import { UserHome } from "@/components/home/user-home";
import { asReader } from "@/test/read-only";
import { notification, task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { RUNNER_POLL_MS } from "@/lib/refresh-times";

const PAUSE = { cause: "person", until: null, pool: "acme/linux", machine_id: null } as const;

test("the user home: project cards lead to their project, those needing you first", async () => {
  seed();

  renderWithRouter(<UserHome onDismissDeleted={() => undefined} />);

  const projects = await screen.findByRole("region", { name: "Your projects" });
  const cards = await within(projects).findAllByRole("link", { name: /need you/ });
  expect(cards.map((card) => card.getAttribute("href"))).toEqual([
    "/projects/acme",
    "/projects/shop",
  ]);
  // only the question needs you
  await within(projects).findByText(/2 running · 1 paused · 1 next/);
  expect(cards[0]).toHaveTextContent(
    /^acmeActive→1 need you · 2 running · 1 paused · 1 next3 merged/,
  );
  expect(within(projects).getByRole("link", { name: "Your projects" })).toHaveAttribute(
    "href",
    "/projects",
  );
});

test("a project's Queue: what runs and what it does, and what is up next in order", async () => {
  seed();

  renderWithRouter(<ProjectHomeView project="acme" />);

  const running = await screen.findByRole("list", { name: "Running" });
  expect(
    within(running)
      .getAllByRole("listitem")
      .map((row) => row.textContent),
  ).toEqual([
    // the task waiting on you (Asks#1) is in Needs you, not here
    expect.stringMatching(/^Busy task#2Implement/),
  ]);

  const next = await screen.findByRole("list", { name: "Next up" });
  expect(
    within(next)
      .getAllByRole("listitem")
      .map((row) => row.textContent),
  ).toEqual([
    expect.stringMatching(/^1First up#5/),
    expect.stringMatching(/^2Second up#6/),
    expect.stringMatching(/^3After the first#7.*after #5/),
  ]);
  expect(within(next).getAllByRole("link", { name: "#5" })).toHaveLength(2); // its row, and "after #5"
  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("7");
  // a project's week adds its cost and human actions per day, which the user home leaves to each project
  expect(screen.getByRole("heading", { name: "Cost per day" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Human actions per day" })).toBeInTheDocument();

  // each heading opens the page that lists it all
  expect(screen.getByRole("link", { name: /^Inbox/ })).toHaveAttribute(
    "href",
    "/projects/acme/inbox",
  );
  expect(screen.getByRole("link", { name: /^Queue/ })).toHaveAttribute(
    "href",
    "/projects/acme/tasks",
  );
  expect(await screen.findByRole("link", { name: /^Recently finished/ })).toHaveAttribute(
    "href",
    "/projects/acme/tasks?view=finished",
  );
  expect(screen.getByRole("link", { name: /^Last 7 days/ })).toHaveAttribute(
    "href",
    "/projects/acme/insights?range=7d",
  );
});

test("a project's Queue shows its paused runs apart, and only the parts with something in them", async () => {
  seed();
  seedTasks({ paused: [going({ key: "gh:acme/app#8", title: "Stopped" }, { paused: PAUSE })] });
  renderWithRouter(<ProjectHomeView project="acme" />);

  const list = await screen.findByRole("list", { name: "Paused" });
  expect(within(list).getByRole("listitem")).toHaveTextContent(
    /^Stopped#8until a person resumes pool linux/,
  );
  expect(screen.queryByRole("list", { name: "Running" })).toBeNull();
  expect(screen.queryByRole("list", { name: "Next up" })).toBeNull();
  expect(screen.getByRole("link", { name: /^Queue/ })).toHaveTextContent("1");
});

test.each([
  { running: 4, paused: 3, lists: { Running: 4, Paused: 1 }, more: "5 more" },
  { running: 6, paused: 0, lists: { Running: 5 }, more: "4 more" },
  { running: 25, paused: 22, lists: { Running: 5 }, more: "45 more" },
])(
  "a project's Queue shows 5 rows, what runs first: $running running, $paused paused, 3 next up",
  async ({ running, paused, lists, more }) => {
    seed();
    const tasks = Array.from({ length: running + paused }, (_, index) =>
      going(
        { key: `gh:acme/app#${String(100 + index)}` },
        index >= running ? { paused: PAUSE } : {},
      ),
    );
    seedTasks({
      running: tasks.slice(0, running),
      paused: tasks.slice(running),
      next: [5, 6, 7].map((id) => task({ key: `gh:acme/app#${String(id)}` })),
    });
    renderWithRouter(<ProjectHomeView project="acme" />);

    const queue = await screen.findByRole("region", { name: /^Queue/ });
    expect(await within(queue).findByRole("link", { name: more })).toHaveAttribute(
      "href",
      "/projects/acme/tasks",
    );
    const shown = within(queue)
      .getAllByRole("list")
      .map((list) => [
        list.getAttribute("aria-label"),
        within(list).getAllByRole("listitem").length,
      ]);
    expect(Object.fromEntries(shown)).toEqual(lists);
    // each heading counts all it has, not its rows
    expect(within(queue).getByRole("heading", { name: /^Running/ })).toHaveTextContent(
      `Running ${String(running)}`,
    );
    expect(within(queue).getByRole("link", { name: /^Queue/ })).toHaveTextContent(
      String(running + paused + 3),
    );
  },
);

test("a run whose machine goes silent moves to Paused with no hint, though nothing was paused", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  onTestFinished(() => {
    vi.useRealTimers();
  });
  seed();
  renderWithRouter(<ProjectHomeView project="acme" />);
  expect(await screen.findByRole("list", { name: "Running" })).toHaveTextContent("Busy task");

  seedTasks({ paused: [going({ key: "gh:acme/app#2", title: "Busy task" }, { paused: PAUSE })] });
  await act(() => vi.advanceTimersByTimeAsync(RUNNER_POLL_MS));

  expect(await screen.findByRole("list", { name: "Paused" })).toHaveTextContent("Busy task");
  expect(screen.queryByRole("list", { name: "Running" })).toBeNull();
});

test("a project's Queue with nothing in it says so once", async () => {
  seed();
  seedTasks({});
  renderWithRouter(<ProjectHomeView project="acme" />);
  expect(await screen.findByText("The queue is empty")).toBeVisible();
});

test("a project's Inbox: its first 5 rows as the API orders them, and how many more", async () => {
  seed();
  const items = Array.from({ length: 7 }, (_, at) =>
    notification({ id: at + 1, task_key: `gh:acme/app#${String(at + 1)}`, run_id: null }),
  );
  const news = notification({ id: 8, notification_type: "run_failed", informs: true });
  seedInbox([...items, news], [{ key: "gh:acme/app#7", title: "Urgent one", priority: "urgent" }]);
  renderWithRouter(<ProjectHomeView project="acme" />);

  const list = await screen.findByRole("list", { name: "Inbox" });
  const rows = within(list).getAllByRole("link");
  expect(rows).toHaveLength(5);
  expect(rows[0]).toHaveTextContent(/^Urgent one.*urgent/);
  expect(rows[0]).toHaveAttribute("href", "/projects/acme/inbox?item=7");
  expect(screen.getByRole("link", { name: /^Inbox\s*7$/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "2 more" })).toHaveAttribute(
    "href",
    "/projects/acme/inbox",
  );
});

test("a public view of a project's home has its Queue and its Inbox, read under the project", async () => {
  const { inbox } = seed();

  renderWithRouter(asReader(<ProjectHomeView project="acme" />));

  expect(await screen.findByRole("list", { name: "Next up" })).toBeInTheDocument();
  expect(await screen.findByRole("list", { name: "Running" })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: /^Inbox/ })).toBeInTheDocument();
  expect(inbox).toEqual([["acme", "?asks=true&limit=5"]]);
});
