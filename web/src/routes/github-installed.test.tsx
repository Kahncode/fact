import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect, test } from "vitest";

import { reachableRepositoriesQuery } from "@/api/queries";
import { routeTree } from "@/router";
import { http, server } from "@/test/server";

// GitHub's return from the App's install, `/github/installed` (lib/github-install.ts), through the app's own routes.

function arrive(path: string) {
  server.use(
    http.untyped.get("/api/v1/auth/session", () =>
      HttpResponse.json({ auth_class: "user", name: "Ada" }),
    ),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
    http.untyped.get("/api/v1/*", () => new HttpResponse(null, { status: 404 })),
  );
  const history = createMemoryHistory();
  history.replace("/before");
  history.push(path);
  const router = createRouter({ routeTree, history });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(reachableRepositoriesQuery.queryKey, {
    app_slug: "fact",
    install_url: "https://github.com/apps/fact/installations/new",
    error: null,
    repositories: [],
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, history, client };
}

test("back from GitHub, the person lands in place on the page the install link was on, the repositories read again", async () => {
  const { router, history, client } = arrive(
    "/github/installed?state=%2Fprojects%2Facme%2Fsettings&installation_id=1&setup_action=update",
  );

  await expect.poll(() => router.state.location.href).toBe("/projects/acme/settings");
  expect(history.length).toBe(2); // replaced, not pushed: Back leaves for the page before GitHub
  expect(client.getQueryState(reachableRepositoriesQuery.queryKey)?.isInvalidated).toBe(true);
});

test("without a state, from a change made on GitHub, the person lands on Home", async () => {
  const { router } = arrive("/github/installed?installation_id=1&setup_action=update");

  await expect.poll(() => router.state.location.href).toBe("/");
});
