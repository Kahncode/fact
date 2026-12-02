import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen, within } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { routeTree } from "@/router";
import { expectReadOnly } from "@/test/read-only";
import { http, server } from "@/test/server";

// The public view through the app's own routes and shell (docs/spec/11-ui-and-notifications.md, Public view): signed
// out, a public project's pages open read only; `/` and a private or unknown project go to the login page. What the
// viewer may do comes from the project's `access` alone, so a signed-in admin sees the whole shell.

const DEMO: Schemas["ProjectDetail"] = {
  id: 1,
  name: "demo",
  home_repo: "example/demo",
  repositories: [],
  status: "active",
  paused: false,
  visibility: "public",
  access: "read",
  open_runs: 0,
};

/** The API for a visitor signed out (`signedIn` false) or an admin, `demo` public and every other project unknown. */
function serve(signedIn: boolean) {
  const access = signedIn ? "write" : "read";
  server.use(
    http.untyped.get("/api/v1/auth/session", () =>
      signedIn
        ? HttpResponse.json({ auth_class: "user", name: "Ada" })
        : new HttpResponse(null, { status: 401 }),
    ),
    http.untyped.get("/api/v1/projects/:project", ({ params }) =>
      params.project === "demo"
        ? HttpResponse.json({ ...DEMO, access })
        : new HttpResponse(null, { status: 404 }),
    ),
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])),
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

test.each(["/", "/projects/secret/runs", "/projects"])(
  "signed out, %s goes to the login page",
  async (path) => {
    serve(false);
    const router = renderAt(path);
    await expect.poll(() => router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toEqual({ redirect: path });
  },
);

test("signed out, a public project's page shows read only: the banner, no Inbox, Settings or switcher", async () => {
  serve(false);
  const router = renderAt("/projects/demo/runs");

  const banner = await screen.findByText("Public view, read only.");
  expect(banner.closest("[role=status]")).toHaveTextContent("Sign in to interact.");
  expect(router.state.location.pathname).toBe("/projects/demo/runs");
  const tabs = within(screen.getByRole("navigation", { name: "Project" }));
  expect(tabs.getAllByRole("link").map((link) => link.textContent)).toEqual([
    "Home",
    "Tasks",
    "Runs",
    "Insights",
  ]);
  expect(screen.queryByRole("button", { expanded: false, name: /^demo/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /^Notifications/ })).not.toBeInTheDocument();
  await expectReadOnly(screen.getByRole("button", { name: "New task" }));
});

test("signed out, a public project's Settings opens its Home", async () => {
  serve(false);
  const router = renderAt("/projects/demo/settings");
  await expect.poll(() => router.state.location.pathname).toBe("/projects/demo");
});

test("an admin of the project sees none of it: every tab, the switcher, New task", async () => {
  serve(true);
  renderAt("/projects/demo/runs");

  const tabs = within(await screen.findByRole("navigation", { name: "Project" }));
  await expect
    .poll(() => tabs.getAllByRole("link").map((link) => link.textContent))
    .toEqual(["Home", "Inbox", "Tasks", "Runs", "Insights", "Settings"]);
  expect(screen.getByRole("button", { expanded: false, name: /^demo/ })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "New task" })).toBeEnabled();
  expect(screen.queryByText("Public view, read only.")).not.toBeInTheDocument();
});
