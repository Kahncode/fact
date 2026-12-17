import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRouter,
  RouterProvider,
  type HistoryState,
} from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { FACTORY_PROJECT } from "@/lib/factory";
import { routeTree } from "@/router";
import { http, server } from "@/test/server";

// The user home before and once there is a project of your own (docs/spec/ui-home.md, Home), through
// the app's own routes and shell.

function project(id: number, name: string): Schemas["ProjectOut"] {
  return {
    id,
    name,
    home_repo: `example/${name}`,
    repositories: [],
    status: "active",
    paused: false,
    visibility: "private",
    access: "admin",
    open_runs: 0,
  };
}

const FACTORY = project(1, FACTORY_PROJECT);

function renderHome(projects: Schemas["ProjectOut"][], path: string, state: HistoryState = {}) {
  server.use(
    http.untyped.get("/api/v1/auth/session", () =>
      HttpResponse.json({ auth_class: "user", name: "Ada" }),
    ),
    http.get("/api/v1/projects", ({ response }) => response(200).json(projects)),
    http.get("/api/v1/github/repositories", ({ response }) =>
      response(200).json({ app_slug: "fact", install_url: null, error: null, repositories: [] }),
    ),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
    // the rest of the shell and of the home: nothing to show
    http.untyped.get("/api/v1/*", () => new HttpResponse(null, { status: 404 })),
  );
  const history = createMemoryHistory();
  history.replace(path, state);
  const router = createRouter({
    routeTree,
    history,
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

test("with only the factory project, home opens New project, without Home's tabs, keeping the deleted notice", async () => {
  const router = renderHome([FACTORY], "/", { deletedProject: "shop" });

  expect(
    await screen.findByRole("heading", { level: 1, name: "Start your first project" }),
  ).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/new/project");
  expect(screen.queryByRole("navigation", { name: "Home" })).not.toBeInTheDocument();

  expect(screen.getByText("shop").closest("[role=status]")).toHaveTextContent(
    "The project shop was deleted.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await expect.poll(() => screen.queryByText("shop")).toBeNull();
});

test("with a project of your own, home stays, with its tabs", async () => {
  const router = renderHome([FACTORY, project(2, "shop")], "/");

  expect(await screen.findByRole("navigation", { name: "Home" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/");
});
