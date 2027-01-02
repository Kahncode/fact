import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { routeTree } from "@/router";
import { projectProblem } from "@/test/fixtures";
import { http, server } from "@/test/server";

// the stream's hints refetch at the end of a window: a short one here, their real lengths are
// `live-updates.refetch.test.tsx`'s
vi.mock("@/lib/refresh-times", async (original) => ({
  ...(await original<object>()),
  WINDOW_MS: { chat: 20, open: 20, count: 20, list: 20, insights: 20 },
}));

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
  settings: { pools: [{ name: "default", priority: 0 }] },
};

const NO_RUNNER = projectProblem({
  case: "no_runner",
  severity: "error",
  title:
    "No runner connected: nothing in this project runs until a machine joins the project's pool.",
  detail: "",
  reason: "",
});

const ONBOARDING: Schemas["Onboarding"] = {
  project: "widgets",
  status: "onboarding",
  home: "example/widgets",
  default_branch: "main",
  task_source: "github",
  runner_pool: "default",
  fact_version: "0.28.0",
  docs_url: "https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/",
  docs_pages: [],
  check_command: "uvx fact-check .fact",
  webhooks: true,
  starter_files: [],
};

/** Serve `widgets` with its `status`; once abandoned, it is gone. */
function serve(initial: "onboarding" | "active") {
  const state = {
    abandoned: false,
    status: initial,
    connected: false,
    hint: undefined as ((change: object) => void) | undefined,
  };
  const detail = () =>
    state.abandoned
      ? new HttpResponse(null, { status: 404 })
      : HttpResponse.json({ ...PROJECT, status: state.status });
  server.use(
    http.untyped.get("/api/v1/auth/session", () =>
      HttpResponse.json({ auth_class: "user", name: "Ada" }),
    ),
    http.untyped.get("/api/v1/projects", () =>
      // another project keeps the home a home: without one, it opens New project
      HttpResponse.json([
        { ...PROJECT, id: 5, name: "shop", status: "active" },
        ...(state.abandoned ? [] : [{ ...PROJECT, status: state.status }]),
      ]),
    ),
    http.untyped.get("/api/v1/projects/widgets", detail),
    http.get("/api/v1/projects/{project}/onboarding", ({ response }) =>
      response(200).json({ ...ONBOARDING, status: state.status }),
    ),
    http.get("/api/v1/projects/{project}/problems", ({ response }) =>
      response(200).json([NO_RUNNER]),
    ),
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json([])),
    http.delete("/api/v1/projects/{project}", ({ response }) => {
      state.abandoned = true;
      return response(204).empty();
    }),
    sse(`${window.location.origin}/api/v1/stream`, ({ client, request }) => {
      client.send({ retry: 10_000 });
      // the signed-in page's stream, its project's and the notifications' (the first, before the session, is public)
      state.connected = new URL(request.url).searchParams.getAll("topic").includes("notifications");
      state.hint = (change) => {
        client.send({ data: JSON.stringify(change) });
      };
    }),
    http.untyped.get("/api/v1/*", () => new HttpResponse(null, { status: 404 })),
  );
  return state;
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

  await waitFor(() => {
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

test("a push that makes the config read moves the open page on to Connect a runner, with no reload", async () => {
  const state = serve("onboarding");
  open("/projects/widgets/onboarding");
  expect(await screen.findByRole("heading", { name: "Set up widgets" })).toBeInTheDocument();
  await expect.poll(() => state.connected).toBe(true);

  state.status = "active"; // the push recorded itself on the project and made it live: the stream says the project changed
  state.hint?.({ type: "project", id: "4", project: "widgets" });

  expect(await screen.findByRole("heading", { name: "widgets is live" })).toBeInTheDocument();
});

test("a project that did not load says why, never Not found", async () => {
  serve("active");
  server.use(
    http.untyped.get("/api/v1/projects/widgets", () =>
      HttpResponse.json({ detail: "the database is down" }, { status: 503 }),
    ),
  );
  open("/projects/widgets");

  expect(
    await screen.findByText("Could not load project widgets: the database is down"),
  ).toBeInTheDocument();
  expect(screen.queryByText("No project named widgets")).toBeNull();
});
