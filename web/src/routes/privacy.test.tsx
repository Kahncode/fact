import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { HttpResponse } from "msw";
import { beforeEach, expect, test } from "vitest";

import { routeTree } from "@/router";
import { NO_TELEMETRY } from "@/test/fixtures";
import { http, server } from "@/test/server";

// The privacy notice (`/privacy`): open signed out, linked from the login page, naming both processors.

beforeEach(() => {
  server.use(
    http.untyped.get("/api/v1/auth/session", () => new HttpResponse(null, { status: 401 })),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.23.0",
        factory_sha: "abc",
        open: [],
        telemetry: NO_TELEMETRY,
      }),
    ),
  );
});

function renderAt(path: string) {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

test("signed out, the privacy notice says what Sentry and PostHog receive and what never leaves fact", async () => {
  renderAt("/privacy");

  expect(await screen.findByRole("heading", { level: 1, name: "Privacy" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "What never leaves fact" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Sentry: fact's own errors" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "PostHog: how fact is used" })).toBeInTheDocument();
});

test("the login page links to the privacy notice", async () => {
  renderAt("/login");

  const link = await screen.findByRole("link", { name: /^Privacy/ });
  expect(link).toHaveAttribute("href", "/privacy");
});
