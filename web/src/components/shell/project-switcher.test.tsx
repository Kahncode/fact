import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { act, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { openProjectSwitcher } from "@/lib/shortcuts";
import { tabRoute } from "@/lib/switch-tab";
import { http, server } from "@/test/server";

function project(id: number, name: string): Schemas["ProjectOut"] {
  return {
    id,
    name,
    home_repo: `example/${name}`,
    repositories: [],
    status: "active",
    paused: false,
    visibility: "private",
    access: "write",
    open_runs: 0,
    quiet: false,
    first_sync_requested: false,
    starved: false,
  };
}

test.each([
  ["/projects/acme/tasks/gh%3Aacme%2Fapp%2312", "acme", "/projects/$project/tasks"],
  ["/projects/acme/runs", "acme", "/projects/$project/runs"],
  ["/projects/acme", "acme", "/projects/$project"],
  ["/projects/acme/onboarding", "acme", "/projects/$project"], // not a tab: the project's home
  ["/projects/projects/runs", "projects", "/projects/$project/runs"], // a project named as the namespace
  ["/projects", "projects", "/projects/$project"], // the Projects page, not the project `projects`
  ["/projects", undefined, "/projects/$project"],
])("switching from %s keeps its tab", (pathname, current, expected) => {
  expect(tabRoute(pathname, current)).toBe(expected);
});

test("the switcher opens on g p and lists Home, each project on the same tab, and All projects, read as it opens", async () => {
  const read: string[] = [];
  server.use(
    http.get("/api/v1/projects", ({ response }) => {
      read.push("projects");
      return response(200).json([project(1, "acme"), project(2, "shop")]);
    }),
    http.get("/api/v1/needs-you-counts", ({ response }) =>
      response(200).json([{ project: "acme", tasks: 2 }]),
    ),
    http.get("/api/v1/project-activity", ({ response }) => {
      read.push("activity");
      const idle = { running: 0, paused: 0, next_up: 0, failed_runs: 0, merged_days: [] };
      return response(200).json([
        { ...idle, project: "shop", cost_usd: "12.5", cost_unknown_steps: 0 },
      ]);
    }),
  );
  const root = createRootRoute({ component: () => <ProjectSwitcher current="acme" /> });
  const router = createRouter({
    routeTree: root,
    history: createMemoryHistory({ initialEntries: ["/projects/acme/runs/r1"] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  const button = await screen.findByRole("button", { name: "acme" });
  expect(read).toEqual([]); // closed, it reads neither the projects nor their activity

  act(() => {
    openProjectSwitcher();
  });

  const menu = await screen.findByRole("menu", { name: "Switch project" });
  expect(within(menu).getByRole("menuitem", { name: /^Home/ })).toHaveAttribute("href", "/");
  expect(await within(menu).findByRole("menuitem", { name: /^shop/ })).toHaveAttribute(
    "href",
    "/projects/shop/runs",
  );
  expect(within(menu).getByRole("menuitem", { name: "All projects →" })).toHaveAttribute(
    "href",
    "/projects",
  );
  expect(within(menu).queryByText(/New project/)).toBeNull();
  await within(menu).findByText(/0 merged this week/);
  // what needs you is on the project's row alone, never on the button or Home's row
  expect(await within(menu).findByRole("menuitem", { name: /^acme.*2 need you/ })).toBeVisible();
  expect(button).toHaveAccessibleName("acme");
  expect(within(menu).getByRole("menuitem", { name: /^Home/ })).not.toHaveTextContent(/\d/);
  // the switcher stays compact: no state and no cost
  expect(menu).not.toHaveTextContent(/Active|\$/);
});
