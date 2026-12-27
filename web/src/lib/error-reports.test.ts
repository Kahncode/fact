import * as Sentry from "@sentry/react";
import { QueryClient } from "@tanstack/react-query";
import { http as raw, HttpResponse } from "msw";
import { afterEach, expect, test, vi } from "vitest";

import { api } from "@/api/client";
import { startErrorReports } from "@/lib/error-reports";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { http, server } from "@/test/server";

// Each test starts with Sentry unset: whatever a test started is closed and dropped after it.
afterEach(async () => {
  vi.unstubAllEnvs();
  await Sentry.close();
  Sentry.getCurrentScope().setClient(undefined);
});

const DSN = "https://public@sentry.example/1";

function serveVersion(sentry_dsn: string | null) {
  server.use(
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.23.0",
        factory_sha: "a".repeat(40),
        local_factory: false,
        open: [],
        telemetry: { ...NO_TELEMETRY, sentry_dsn, sentry_environment: "test" },
        agents: AGENTS,
      }),
    ),
  );
}

test("without a DSN Sentry is not started", async () => {
  serveVersion(null);
  expect(await startErrorReports(new QueryClient())).toBe(false);
  expect(Sentry.getClient()).toBeUndefined();
});

test("on the hosted factory's data the dev server reports nothing", async () => {
  vi.stubEnv("MODE", "hosted");
  serveVersion(DSN);
  expect(await startErrorReports(new QueryClient())).toBe(false);
  expect(Sentry.getClient()).toBeUndefined();
});

test("a 5xx or a network error is one event tagged with its route; a 4xx is none", async () => {
  serveVersion(DSN);
  // The SDK's own envelopes (its session) go to the DSN's host
  server.use(raw.post("https://sentry.example/*", () => new HttpResponse(null, { status: 200 })));
  expect(await startErrorReports(new QueryClient())).toBe(true);
  expect(Sentry.getClient()?.getOptions().release).toBe("fact@0.23.0+aaaaaaaaaaaa");
  const events: Sentry.Event[] = [];
  Sentry.addEventProcessor((event) => {
    events.push(event);
    return null;
  });
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      params.run_id === "broken"
        ? response.untyped(
            new HttpResponse(null, { status: 500, headers: { "X-Request-ID": "req-1" } }),
          )
        : response.untyped(new HttpResponse(null, { status: 409 })),
    ),
  );

  await api.GET("/api/v1/runs/{run_id}", { params: { path: { run_id: "broken" } } });
  await api.GET("/api/v1/runs/{run_id}", { params: { path: { run_id: "refused" } } });

  expect(events).toHaveLength(1);
  expect(events[0]?.tags).toMatchObject({
    method: "GET",
    route: "/api/v1/runs/{run_id}",
    status: 500,
    request_id: "req-1",
  });

  server.use(http.get("/api/v1/runs/{run_id}", () => HttpResponse.error()));
  await expect(
    api.GET("/api/v1/runs/{run_id}", { params: { path: { run_id: "unreachable" } } }),
  ).rejects.toThrow();
  expect(events).toHaveLength(2);
  expect(events[1]?.tags).toMatchObject({
    route: "/api/v1/runs/{run_id}",
    status: "network-error",
  });
});
