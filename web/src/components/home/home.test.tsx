import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { ProjectHomeView } from "@/components/home/home";
import { seed } from "@/components/home/home.fixtures";
import { UserHome } from "@/components/home/user-home";
import { asReader } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";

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
  await within(projects).findByText(/2 running · 1 next/);
  expect(cards[0]).toHaveTextContent(/^acme→1 need you · 2 running · 1 next3 merged this week/);
  expect(within(projects).getByRole("link", { name: "All projects →" })).toHaveAttribute(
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

test("a public view of a project's home has its Queue and its Inbox, read under the project", async () => {
  const { inbox } = seed();

  renderWithRouter(asReader(<ProjectHomeView project="acme" />));

  expect(await screen.findByRole("list", { name: "Next up" })).toBeInTheDocument();
  expect(await screen.findByRole("list", { name: "Running" })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: /^Inbox/ })).toBeInTheDocument();
  expect(new Set(inbox)).toEqual(new Set(["acme"]));
});
