import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import { HttpResponse, sse } from "msw";

import type { Schemas } from "@/api/client";
import { routeTree } from "@/router";
import { http, server } from "@/test/server";

// The public project `demo` and who looks at it, for the tests of the public view and of each role.

const SETTINGS = {
  task_source: { type: "github", repo: "example/demo" },
  repositories: [{ full_name: "example/demo", role: "app", default_branch: "main" }],
  defaults: { harness: "claude-code", model: "sonnet" },
};

export const DEMO: Schemas["ProjectDetail"] = {
  id: 1,
  name: "demo",
  home_repo: "example/demo",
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

export type Role = "anonymous" | "viewer" | "member" | "admin";

export const ACCESS = {
  anonymous: "read",
  viewer: "read",
  member: "write",
  admin: "admin",
} as const;

/** The API for a visitor signed out or a person of `role` on `demo`, every other project unknown. */
export function serve(role: Role) {
  const signedIn = role !== "anonymous";
  const access = ACCESS[role];
  server.use(
    http.untyped.get("/api/v1/auth/session", () =>
      signedIn
        ? HttpResponse.json({ auth_class: "user", name: "Ada" })
        : new HttpResponse(null, { status: 401 }),
    ),
    http.untyped.get("/api/v1/projects/:project", ({ params }) =>
      params.project === "demo"
        ? HttpResponse.json({ ...DEMO, access, settings: access === "read" ? null : SETTINGS })
        : new HttpResponse(null, { status: 404 }),
    ),
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/chats", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json({ workflows: [] }),
    ),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
    // the rest of the shell (the version line, and signed in the switcher, the notifications): nothing to show
    http.untyped.get("/api/v1/*", () => new HttpResponse(null, { status: signedIn ? 404 : 401 })),
  );
}

export function renderAt(path: string) {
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
