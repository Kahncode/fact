import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { afterEach, expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { routeTree } from "@/router";
import { now } from "@/lib/clock";
import { forgetDemo, loadDemo } from "@/lib/demo";
import { rangeStart } from "@/lib/insights";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { http, server } from "@/test/server";

// The demo (docs/spec/demo.md, The demo): the API names it in `GET /version`, and the UI opens its project from `/`
// and `/login`, shows the demo's banner with no sign-in, and takes the snapshot's moment as now, months later too.

const MOMENT = "2026-12-13T05:30:00Z";
const MONTHS_LATER = new Date("2027-04-02T12:00:00Z");

const FACT: Schemas["ProjectDetail"] = {
  id: 1,
  name: "fact",
  home_repo: "example/fact",
  repositories: [],
  status: "active",
  paused: false,
  visibility: "public",
  access: "read",
  open_runs: 0,
  quiet: false,
  first_sync_requested: false,
  starved: false,
};

function serve(demo: Schemas["DemoOut"] | null) {
  server.use(
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.24.0",
        factory_sha: "abc",
        local_factory: false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
        demo,
      }),
    ),
    http.untyped.get("/api/v1/auth/session", () => new HttpResponse(null, { status: 401 })),
    http.untyped.get("/api/v1/projects/:project", ({ params }) =>
      params.project === "fact"
        ? HttpResponse.json({ ...FACT, settings: null, settings_error: null })
        : new HttpResponse(null, { status: 404 }),
    ),
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
    http.untyped.get("/api/v1/*", () => new HttpResponse(null, { status: 401 })),
  );
}

function renderAt(path: string) {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

afterEach(() => {
  forgetDemo();
  vi.useRealTimers();
});

test.each(["/", "/login"])(
  "in the demo, %s opens its project, with the demo's banner and no sign-in",
  async (path) => {
    serve({ project: "fact", now: MOMENT });
    const router = renderAt(path);

    await expect.poll(() => router.state.location.pathname).toBe("/projects/fact");
    const banner = (await screen.findByText("Demo:")).closest("[role=status]");
    expect(banner).toHaveTextContent(
      "Demo: a static snapshot of fact building fact, edited to show every state. Read only.",
    );
    expect(screen.getByRole("link", { name: "sofact.dev" })).toHaveAttribute(
      "href",
      "https://sofact.dev",
    );
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
    expect(screen.queryByText("Public view, read only.")).not.toBeInTheDocument();
  },
);

test("in the demo, now is the snapshot's moment months later: relative times and the last 7 days", async () => {
  vi.useFakeTimers({ now: MONTHS_LATER, toFake: ["Date"] });
  serve({ project: "fact", now: MOMENT });
  await loadDemo();

  expect(now().toISOString()).toBe("2026-12-13T05:30:00.000Z");
  expect(rangeStart("7d", now()).toISOString().slice(0, 10)).toBe("2026-12-07");
  render(<RelativeTime value="2026-12-13T03:30:00Z" />);
  expect(screen.getByText("2 hours ago")).toBeInTheDocument();
});

test("outside the demo, the public view's banner and the system's clock", async () => {
  vi.useFakeTimers({ now: MONTHS_LATER, toFake: ["Date"] });
  serve(null);
  renderAt("/projects/fact");

  expect(await screen.findByText("Public view, read only.")).toBeInTheDocument();
  expect(screen.queryByText("Demo:")).not.toBeInTheDocument();
  expect(now().getTime()).toBe(MONTHS_LATER.getTime());
});
