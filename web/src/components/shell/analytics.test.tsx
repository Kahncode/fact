import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { render, waitFor } from "@testing-library/react";
import { HttpResponse } from "msw";
import type { CaptureResult, PostHogConfig } from "posthog-js";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { Analytics } from "@/components/shell/analytics";
import { resetAnalytics, startAnalytics } from "@/lib/analytics";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { http, server } from "@/test/server";

// The UI's product analytics (docs/spec/telemetry.md, Product analytics): pageviews alone, by route template,
// no autocapture or replay, identified by fact's user id, cookieless signed out, and nothing at all without the key.

const posthog = vi.hoisted(() => ({
  init: vi.fn<(key: string, config: Partial<PostHogConfig>) => void>(),
  capture: vi.fn(),
  identify: vi.fn(),
  reset: vi.fn(),
  opt_in_capturing: vi.fn(),
  opt_out_capturing: vi.fn(),
}));
vi.mock("posthog-js", () => ({ default: posthog }));
// the real `startAnalytics`, watched: its call is the moment the component has decided whether PostHog starts
vi.mock("@/lib/analytics", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/analytics")>();
  return { ...actual, startAnalytics: vi.fn(actual.startAnalytics) };
});

const KEY: Schemas["TelemetryOut"] = {
  ...NO_TELEMETRY,
  posthog_api_key: "phc_key",
  posthog_host: "https://eu.i.posthog.com",
};
const PAGE = "/projects/secret-project/runs/run-1234";

function serve(telemetry: Schemas["TelemetryOut"], userId: number | null) {
  server.use(
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.23.0",
        factory_sha: "abc",
        local_factory: false,
        open: [],
        telemetry,
        agents: AGENTS,
      }),
    ),
    http.untyped.get("/api/v1/auth/session", () =>
      userId === null
        ? new HttpResponse(null, { status: 401 })
        : HttpResponse.json({ auth_class: "user", user_id: userId }),
    ),
  );
}

function renderAt(path: string) {
  const root = createRootRoute({
    component: () => (
      <>
        <Analytics />
        <Outlet />
      </>
    ),
  });
  const run = createRoute({
    getParentRoute: () => root,
    path: "/projects/$project/runs/$run",
    component: () => <p>run</p>,
  });
  const router = createRouter({
    routeTree: root.addChildren([run]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

function initConfig() {
  const [key, config] = posthog.init.mock.calls[0] ?? ["", {}];
  return { key, config };
}

beforeEach(() => {
  resetAnalytics();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.clearAllMocks();
});

test("signed in, it sends one pageview by route template, identified by fact's user id", async () => {
  serve(KEY, 42);

  renderAt(PAGE);

  await waitFor(() => {
    expect(posthog.capture).toHaveBeenCalledWith("$pageview");
  });
  const { key, config } = initConfig();
  expect(key).toBe("phc_key");
  expect(config).toMatchObject({
    api_host: "https://eu.i.posthog.com",
    autocapture: false,
    capture_pageview: false,
    capture_pageleave: false,
    disable_session_recording: true,
    opt_out_capturing_by_default: false,
  });
  expect(posthog.identify).toHaveBeenCalledWith("42");
  expect(posthog.capture).toHaveBeenCalledTimes(1);
  // what leaves: the route template, never the page's own URL, title or referrer
  const event: CaptureResult = {
    uuid: "u",
    event: "$pageview",
    properties: {
      $current_url: `${window.location.origin}${PAGE}`,
      $pathname: PAGE,
      $title: "run-1234 · secret-project",
      $referrer: `${window.location.origin}/projects/secret-project`,
    },
    $set_once: { $initial_current_url: PAGE },
  };
  const sent = (config.before_send as (cr: CaptureResult) => CaptureResult)(event);
  expect(sent.properties).toEqual({
    $current_url: `${window.location.origin}/projects/:project/runs/:run`,
    $pathname: "/projects/:project/runs/:run",
  });
  expect(JSON.stringify(sent)).not.toContain("secret-project");
});

test("signed out, it counts the visitor without cookies and identifies no one", async () => {
  serve(KEY, null);

  renderAt(PAGE);

  await waitFor(() => {
    expect(posthog.capture).toHaveBeenCalledWith("$pageview");
  });
  expect(initConfig().config).toMatchObject({
    cookieless_mode: "on_reject",
    opt_out_capturing_by_default: true,
  });
  expect(posthog.opt_out_capturing).toHaveBeenCalled();
  expect(posthog.identify).not.toHaveBeenCalled();
});

test("without the factory's PostHog key nothing starts and nothing is sent", async () => {
  serve(NO_TELEMETRY, 42);

  renderAt(PAGE);

  await waitFor(() => {
    expect(startAnalytics).toHaveBeenCalledWith(NO_TELEMETRY, 42);
  });
  expect(posthog.init).not.toHaveBeenCalled();
  expect(posthog.capture).not.toHaveBeenCalled();
});

test("on the hosted factory's data the dev server sends nothing, with production's key", async () => {
  vi.stubEnv("MODE", "hosted");
  serve(KEY, 42);

  renderAt(PAGE);

  await waitFor(() => {
    expect(startAnalytics).toHaveBeenCalledWith(KEY, 42);
  });
  expect(posthog.init).not.toHaveBeenCalled();
  expect(posthog.capture).not.toHaveBeenCalled();
});
