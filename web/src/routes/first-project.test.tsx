import { focusManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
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
    quiet: false,
    first_sync_requested: false,
    starved: false,
  };
}

const INSTALL_URL = "https://github.com/apps/fact/installations/new";

function reachable(...names: string[]): Schemas["ReachableRepositories"] {
  return {
    app_slug: "fact",
    install_url: INSTALL_URL,
    error: null,
    repositories: names.map((full_name) => ({ full_name, project: null })),
  };
}

function renderHome(
  projects: Schemas["ProjectOut"][],
  path: string,
  state: HistoryState = {},
  repositories = reachable(),
) {
  server.use(
    http.untyped.get("/api/v1/auth/session", () =>
      HttpResponse.json({ auth_class: "user", name: "Ada" }),
    ),
    http.get("/api/v1/projects", ({ response }) => response(200).json(projects)),
    http.get("/api/v1/github/repositories", ({ response }) => response(200).json(repositories)),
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

type AppRouter = ReturnType<typeof renderHome>;

/** Resolves when the router opens `path`: the redirect's own event, however long the first render before it takes. */
function opened(router: AppRouter, path: string): Promise<void> {
  return new Promise((resolve) => {
    const unsubscribe = router.subscribe("onResolved", ({ toLocation }) => {
      if (toLocation.pathname !== path) return;
      unsubscribe();
      resolve();
    });
  });
}

test("with no project, home opens New project, without Home's tabs, keeping the deleted notice", async () => {
  const router = renderHome([], "/", { deletedProject: "shop" });
  await opened(router, "/new/project");

  expect(
    await screen.findByRole("heading", { level: 1, name: "Start your first project" }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "Home" })).not.toBeInTheDocument();

  expect(screen.getByText("shop").closest("[role=status]")).toHaveTextContent(
    "The project shop was deleted.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await expect.poll(() => screen.queryByText("shop")).toBeNull();
});

test("with a project of your own, home stays, with its tabs", async () => {
  const router = renderHome([project(1, "shop")], "/");

  expect(await screen.findByRole("navigation", { name: "Home" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/");
});

test("with no project and no repository reached, the page leads with the steps, the first one installing the App", async () => {
  renderHome([], "/new/project");

  const steps = await screen.findByRole("list", { name: "Steps to your first project" });
  expect(steps.children).toHaveLength(4);
  // the way back from GitHub's install is this page (lib/github-install.ts)
  expect(screen.getByRole("link", { name: "Install the GitHub App" })).toHaveAttribute(
    "href",
    `${INSTALL_URL}?state=%2Fnew%2Fproject`,
  );
  expect(screen.queryByRole("searchbox", { name: "Filter repositories" })).not.toBeInTheDocument();
});

test("a repository installed while the page was in the background is listed once it has the focus", async () => {
  renderHome([], "/new/project");
  await screen.findByRole("link", { name: "Install the GitHub App" });

  server.use(
    http.get("/api/v1/github/repositories", ({ response }) =>
      response(200).json(reachable("acme/shop")),
    ),
  );
  focusManager.setFocused(false);
  focusManager.setFocused(true);

  expect(await screen.findByRole("radio", { name: "acme/shop" })).toBeInTheDocument();
  expect(screen.queryByRole("list", { name: "Steps to your first project" })).toBeNull();
  focusManager.setFocused(undefined);
});

test("back from the App's install on GitHub, the page opens as usual", async () => {
  const back = "/new/project?installation_id=1&setup_action=install";
  renderHome([], back, {}, reachable("acme/shop"));

  expect(await screen.findByRole("radio", { name: "acme/shop" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 1, name: "Start your first project" })).toBeVisible();
});
