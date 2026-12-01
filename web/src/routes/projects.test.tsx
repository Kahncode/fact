import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ProjectsPage } from "@/routes/projects";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

function project(id: number, name: string, paused = false): Schemas["ProjectOut"] {
  return {
    id,
    name,
    home_repo: `example/${name}`,
    repositories: [],
    status: "active",
    paused,
    open_runs: 0,
  };
}

const IDLE = { running: 0, next_up: 0, failed_runs: 0, cost_usd: "0", cost_unknown_steps: 0 };

function seed() {
  const days = ["27", "28", "29"].map((day) => ({ day: `2026-11-${day}`, prs: 0 }));
  server.use(
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([project(1, "acme", true), project(2, "shop"), project(3, "web")]),
    ),
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json({ items: [], count: 0 }),
    ),
    http.get("/api/v1/project-activity", ({ response }) =>
      response(200).json([
        { ...IDLE, project: "acme", merged_days: days },
        {
          project: "shop",
          running: 2,
          next_up: 3,
          merged_days: [{ day: "2026-11-29", prs: 4 }],
          failed_runs: 1,
          cost_usd: "12.5",
          cost_unknown_steps: 1,
        },
        { ...IDLE, project: "web", merged_days: days },
      ]),
    ),
  );
}

function rowNames() {
  const table = screen.getByRole("table", { name: "Projects" });
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("link")[0]?.textContent);
}

test("every project with its 7 days, found by search and filtered by state", async () => {
  seed();

  renderWithRouter(<ProjectsPage />);

  expect(await screen.findByRole("link", { name: "New project" })).toHaveAttribute(
    "href",
    "/new/project",
  );
  const shop = (await screen.findByRole("link", { name: "shop" })).closest("tr");
  await within(shop as HTMLElement).findByText("2 · 3");
  expect(shop).toHaveTextContent(/Active.*2 · 3.*4.*1.*\$12\.50 \+\?/);

  fireEvent.change(screen.getByRole("searchbox", { name: "Search projects" }), {
    target: { value: "example/w" },
  });
  expect(rowNames()).toEqual(["web"]);
  expect(screen.getByRole("group", { name: "State" })).toHaveTextContent("All 1Active 1Paused 0");

  fireEvent.change(screen.getByRole("searchbox", { name: "Search projects" }), {
    target: { value: "" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^Paused/ }));
  expect(rowNames()).toEqual(["acme"]);
});
