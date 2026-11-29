import { fireEvent, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { AllTasks } from "@/components/tasks/tasks-all";
import type { TasksSearch } from "@/lib/tasks-search";
import { task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const PR = { repo: "acme/app", number: 12, url: "https://github.com/acme/app/pull/12" };
const READY = task({
  title: "Ready task",
  priority: "high",
  last_run: {
    id: "r1",
    status: "finished",
    outcome: "failed",
    created_at: "2026-11-29T09:00:00Z",
    prs: [{ ...PR, state: "open", label: null }],
  },
});
const BUG = task({
  key: "gh:acme/app#2",
  id: "2",
  title: "A bug",
  type: "bug",
  labels: ["fact:planned", "type:bug"],
  state: "planned",
  queue: "not_ready",
  position: null,
});
const DONE = task({
  key: "gh:acme/app#3",
  id: "3",
  title: "Done task",
  state: "closed",
  queue: null,
  position: null,
});

function Page({ initial = {} }: { initial?: TasksSearch }) {
  const [search, setSearch] = useState<TasksSearch>({ view: "all", ...initial });
  return <AllTasks project="acme" search={search} onSearchChange={setSearch} />;
}

function serve(scopes: (string | null)[]) {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ query, response }) => {
      scopes.push(query.get("scope"));
      return response(200).json([READY, BUG, DONE]);
    }),
    http.get("/api/v1/projects/{project}/tracker", ({ query, response }) =>
      response(200).json({
        kind: "github",
        tasks_url: "https://github.com/acme/app/issues",
        search_url: `https://github.com/acme/app/issues?q=${query.get("text") ?? ""}`,
      }),
    ),
  );
}

const titles = () =>
  [...screen.getByRole("list", { name: "Tasks" }).querySelectorAll("[data-row-link]")].map(
    (link) => link.textContent,
  );

test("All tasks reads closed tasks too, counts open and closed, and lists each with what fact knows of it", async () => {
  const scopes: (string | null)[] = [];
  serve(scopes);
  renderWithRouter(<Page />);

  expect(await screen.findByRole("button", { name: "2 Open" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(screen.getByRole("button", { name: "1 Closed" })).toBeInTheDocument();
  expect(scopes).toContain("all");
  expect(titles()).toEqual(["Ready task", "A bug"]); // by priority
  const row = screen.getByText("Ready task").closest("li") as HTMLElement;
  expect(row).toHaveTextContent("gh:acme/app#1");
  expect(row).toHaveTextContent("#1 in the queue");
  expect(within(row).getByRole("link", { name: /acme\/app#12/ })).toHaveAttribute("href", PR.url);

  fireEvent.click(screen.getByRole("button", { name: "1 Closed" }));
  expect(titles()).toEqual(["Done task"]);
});

test("the search and filters narrow fact's copy, and offer the same search in the task tracker", async () => {
  serve([]);
  renderWithRouter(<Page initial={{ text: "bug" }} />);

  await screen.findByText("A bug");
  expect(screen.queryByText("Ready task")).toBeNull();
  const notice = screen.getByRole("note");
  expect(
    await within(notice).findByRole("link", { name: /open this search in the task tracker/ }),
  ).toHaveAttribute("href", "https://github.com/acme/app/issues?q=bug");

  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Label" }), {
    target: { value: "fact:ready" },
  });
  expect(titles()).toEqual(["Ready task"]);
});

test("a click anywhere in a row opens fact's page of the task", async () => {
  serve([]);
  const { router } = renderWithRouter(<Page />);

  const row = (await screen.findByText("A bug")).closest("li") as HTMLElement;
  fireEvent.click(within(row).getByText("medium"));
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/acme/tasks/${encodeURIComponent("gh:acme/app#2")}`);
});
