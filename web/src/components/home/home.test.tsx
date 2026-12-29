import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { ProjectHomeView } from "@/components/home/home";
import { seed } from "@/components/home/home.fixtures";
import { UserHome } from "@/components/home/user-home";
import { asReader } from "@/test/read-only";
import { runRow, taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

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
    /^acme→1 need you · 2 running · 1 paused · 1 next3 merged this week/,
  );
  expect(within(projects).getByRole("link", { name: "Your projects" })).toHaveAttribute(
    "href",
    "/projects",
  );
});

test("a project's Queue: what runs and what it does, what is up next in order, and what is held", async () => {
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
  expect(screen.getByText(/^Held/).parentElement).toHaveTextContent(
    "Held 2:1 needs you1 waiting on other tasks",
  );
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
  const paused = { cause: "person", until: null, pool: "acme/linux", machine_id: null } as const;
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ response }) =>
      response(200).json([runRow({ task_key: "gh:acme/app#8", task_title: "Stopped", paused })]),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  renderWithRouter(<ProjectHomeView project="acme" />);

  const list = await screen.findByRole("list", { name: "Paused" });
  expect(within(list).getByRole("listitem")).toHaveTextContent(
    /^Stopped#8until a person resumes pool linux/,
  );
  expect(screen.queryByRole("list", { name: "Running" })).toBeNull();
  expect(screen.queryByRole("list", { name: "Next up" })).toBeNull();
  expect(screen.getByRole("link", { name: /^Queue/ })).toHaveTextContent("1");
});

test("a project's Queue with nothing in it says so once", async () => {
  seed();
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.get("/api/v1/projects/{project}/task-queue", ({ response }) =>
      response(200).json({ groups: [], optimistic: 0, open_tasks: 0 }),
    ),
  );
  renderWithRouter(<ProjectHomeView project="acme" />);
  expect(await screen.findByText("The queue is empty")).toBeVisible();
});

test("a public view of a project's home has its Queue and its Inbox, read under the project", async () => {
  const { inbox } = seed();

  renderWithRouter(asReader(<ProjectHomeView project="acme" />));

  expect(await screen.findByRole("list", { name: "Next up" })).toBeInTheDocument();
  expect(await screen.findByRole("list", { name: "Running" })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: /^Inbox/ })).toBeInTheDocument();
  expect(new Set(inbox)).toEqual(new Set(["acme"]));
});
