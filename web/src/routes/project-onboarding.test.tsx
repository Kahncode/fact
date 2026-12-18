import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { routeTree } from "@/router";
import { http, server } from "@/test/server";

// A project's setup page inside the app's own routes and shell (docs/spec/onboarding.md, The page): what the project's
// layout adds around it, and where Abandon leaves to.

const PROJECT = {
  id: 4,
  name: "widgets",
  home_repo: "example/widgets",
  repositories: [],
  paused: false,
  visibility: "private",
  access: "admin",
  open_runs: 0,
  settings: { runner_pool: "default" },
};

const NO_RUNNER: Schemas["ProjectProblem"] = {
  case: "no_runner",
  severity: "error",
  title: "No runner connected: nothing in this project runs until a machine joins its pool.",
  detail: "",
  reason: "",
};

/** Serve `widgets` with its `status`; once abandoned, it is gone. */
function serve(status: "onboarding" | "active") {
  const state = { abandoned: false };
  const detail = () =>
    state.abandoned
      ? new HttpResponse(null, { status: 404 })
      : HttpResponse.json({ ...PROJECT, status });
  server.use(
    http.untyped.get("/api/v1/auth/session", () =>
      HttpResponse.json({ auth_class: "user", name: "Ada" }),
    ),
    http.untyped.get("/api/v1/projects", () =>
      // another project keeps the home a home: without one, it opens New project
      HttpResponse.json([
        { ...PROJECT, id: 5, name: "shop", status: "active" },
        ...(state.abandoned ? [] : [{ ...PROJECT, status }]),
      ]),
    ),
    http.untyped.get("/api/v1/projects/widgets", detail),
    http.get("/api/v1/projects/{project}/onboarding", ({ response }) =>
      response(200).json({ project: "widgets", status }),
    ),
    http.get("/api/v1/projects/{project}/edit", ({ response }) =>
      response(200).json({ state: "none" }),
    ),
    http.get("/api/v1/projects/{project}/problems", ({ response }) =>
      response(200).json([NO_RUNNER]),
    ),
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json([])),
    http.post("/api/v1/projects/{project}/abandon", ({ response }) => {
      state.abandoned = true;
      return response(200).json({ task_key: "k", closed_prs: [], pr_errors: [] });
    }),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
    http.untyped.get("/api/v1/*", () => new HttpResponse(null, { status: 404 })),
  );
}

function open(path: string) {
  const history = createMemoryHistory();
  history.replace(path);
  const router = createRouter({ routeTree, history });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

// a regression: the refreshed lists fetched the deleted project first, its 404 replaced the page with Not found, and
// the page never left
test("Abandon leaves for the user home", async () => {
  serve("onboarding");
  const router = open("/projects/widgets/onboarding");

  fireEvent.click(await screen.findByRole("button", { name: "Abandon" }));
  fireEvent.click(screen.getByRole("button", { name: "Abandon widgets" }));

  await vi.waitFor(() => {
    expect(router.state.location.pathname).toBe("/");
  });
});

test("a live project's setup page, Connect a runner, has no problem banner; its other pages do", async () => {
  serve("active");
  const router = open("/projects/widgets/onboarding");

  expect(await screen.findByRole("heading", { name: "widgets is live" })).toBeInTheDocument();
  expect(screen.queryByText(NO_RUNNER.title)).toBeNull();

  await router.navigate({ to: "/projects/$project", params: { project: "widgets" } });
  expect(await screen.findByText(NO_RUNNER.title)).toBeInTheDocument();
});
