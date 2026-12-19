import * as Sentry from "@sentry/react";
import type { QueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { versionQuery } from "@/api/queries";
import { mayReport } from "@/lib/telemetry";

// The UI's bugs go to Sentry (`docs/spec/telemetry.md`, Errors, monitors and alerts): uncaught errors and
// unhandled rejections (the SDK's defaults), and API calls that failed with a 5xx or a network error. A 4xx is a refusal
// the page shows, never a bug. Nothing is sent until `GET /api/v1/version` names a DSN: none in dev and tests.

/** What an event may carry: nothing of the person, of a request or of a response (`send_default_pii` off). */
const DATA_COLLECTION = {
  userInfo: false,
  cookies: false,
  httpHeaders: { request: false, response: false },
  httpBodies: [],
  urlQueryParams: false,
  graphQL: { document: false, variables: false },
  genAI: { inputs: false, outputs: false },
  mcp: { inputs: false, outputs: false },
  databaseQueryData: false,
  queues: false,
  stackFrameVariables: false,
  frameContextLines: 5,
} satisfies Sentry.ExhaustiveDataCollection;

/** The release events carry, the API's own (`fact.core.error_reports.release`): `fact@<version>+<12-char sha>`. */
export function releaseOf({ fact_version, factory_sha }: Schemas["VersionOut"]): string {
  return `fact@${fact_version}` + (factory_sha !== "unknown" ? `+${factory_sha.slice(0, 12)}` : "");
}

/**
 * Start Sentry once, from the API's `telemetry`; true when it reports. Without a DSN, or with the API out of reach,
 * nothing is started and nothing is sent. No session replay and no tracing: neither integration is added.
 */
export async function startErrorReports(queryClient: QueryClient): Promise<boolean> {
  if (Sentry.getClient()) return true;
  if (!mayReport()) return false;
  let version: Schemas["VersionOut"];
  try {
    version = await queryClient.query(versionQuery);
  } catch {
    return false;
  }
  const { sentry_dsn, sentry_environment } = version.telemetry;
  if (!sentry_dsn) return false;
  Sentry.init({
    dsn: sentry_dsn,
    environment: sentry_environment ?? undefined,
    release: releaseOf(version),
    dataCollection: DATA_COLLECTION,
  });
  return true;
}

/** A failed request aborted by the page (a query canceled on unmount) is not a bug. */
function aborted(request: Request, error: unknown): boolean {
  return request.signal.aborted || (error instanceof DOMException && error.name === "AbortError");
}

// Every API call that failed with a 5xx or a network error, tagged with its method and route template (one issue per
// route and status, not per filled path) and the response's request id, which finds the API's own logs and event.
// A no-op until Sentry is started.
api.use({
  onResponse({ request, response, schemaPath }) {
    if (response.status < 500) return;
    const requestId = response.headers.get("X-Request-ID");
    Sentry.captureException(
      new Error(`${request.method} ${schemaPath} answered ${String(response.status)}`),
      {
        tags: {
          method: request.method,
          route: schemaPath,
          status: response.status,
          ...(requestId ? { request_id: requestId } : {}),
        },
        fingerprint: ["api-response", request.method, schemaPath, String(response.status)],
      },
    );
  },
  onError({ request, error, schemaPath }) {
    if (aborted(request, error)) return;
    Sentry.captureException(error, {
      tags: { method: request.method, route: schemaPath, status: "network-error" },
      fingerprint: ["api-network-error", request.method, schemaPath],
    });
  },
});
