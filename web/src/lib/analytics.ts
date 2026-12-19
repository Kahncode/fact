import posthog, { type CaptureResult, type Properties } from "posthog-js";

import type { components } from "@/api/schema";
import { mayReport } from "@/lib/telemetry";

// Product analytics in the UI (docs/spec/telemetry.md, Product analytics): pageviews alone, to PostHog, by route
// template (`/projects/:project/runs/:run`), so no project, task or run name leaves the browser. Nothing is sent and
// PostHog is never started without the factory's key (`GET /api/v1/version`'s `telemetry`). No autocapture, no session
// replay, no surveys, flags or other extension; the person is fact's user id, and a signed-out viewer (a public
// project's) is counted without cookies (PostHog's cookieless mode). Every other event is the API's.

type Telemetry = components["schemas"]["TelemetryOut"];

export const POSTHOG_EU_HOST = "https://eu.i.posthog.com";

// What PostHog would read off the page: each is the route template, or left out.
const URL_PROPERTY = /url|href|path|referr|title|search|hash/i;

let started = false;
let identified = false;
let template = "/";

/** A route's path as PostHog sees it: `/projects/$project/runs/$run` is `/projects/:project/runs/:run`. */
export function routeTemplate(fullPath: string): string {
  const path = fullPath.replace(/\$(\w+)/g, ":$1");
  return path.length > 1 ? path.replace(/\/$/, "") : "/";
}

function scrub(properties: Properties): Properties {
  return Object.fromEntries(
    Object.entries(properties).filter(([name]) => !URL_PROPERTY.test(name)),
  );
}

/** Every event as it leaves: its page is the route template, never the page's own URL, title or referrer. */
export function scrubbed(result: CaptureResult | null): CaptureResult | null {
  if (!result) return null;
  const page = { $current_url: `${window.location.origin}${template}`, $pathname: template };
  const cleaned: CaptureResult = {
    ...result,
    properties: { ...scrub(result.properties), ...page },
  };
  if (result.$set) cleaned.$set = scrub(result.$set);
  if (result.$set_once) cleaned.$set_once = scrub(result.$set_once);
  return cleaned;
}

/**
 * Start PostHog once with the factory's key (none: nothing), then follow who is signed in: `userId` identifies them
 * by fact's user id; null (signed out) counts them without cookies.
 */
export function startAnalytics(telemetry: Telemetry, userId: number | null): void {
  const key = telemetry.posthog_api_key;
  if (!key || !mayReport()) return;
  if (!started) {
    posthog.init(key, {
      api_host: telemetry.posthog_host ?? POSTHOG_EU_HOST,
      autocapture: false,
      capture_pageview: false, // sent by `sendPageview`, by template
      capture_pageleave: false,
      disable_session_recording: true,
      capture_heatmaps: false,
      capture_dead_clicks: false,
      rageclick: false,
      capture_exceptions: false, // fact's errors go to Sentry
      capture_performance: false,
      disable_surveys: true,
      disable_product_tours: true,
      disable_conversations: true,
      disable_web_experiments: true,
      advanced_disable_flags: true,
      disable_external_dependency_loading: true,
      save_referrer: false,
      person_profiles: "identified_only",
      cookieless_mode: "on_reject", // opted out (signed out): counted without cookies or storage
      opt_out_capturing_by_default: userId === null,
      before_send: scrubbed,
    });
    started = true;
  }
  if (userId === null) {
    if (identified) posthog.reset();
    identified = false;
    posthog.opt_out_capturing();
    return;
  }
  posthog.opt_in_capturing({ captureEventName: false });
  posthog.identify(String(userId));
  identified = true;
}

/** Send a pageview of the route `path` (a template); nothing before `startAnalytics` started PostHog. */
export function sendPageview(path: string): void {
  if (!started) return;
  template = path;
  posthog.capture("$pageview");
}

/** Forget PostHog's state, between tests. */
export function resetAnalytics(): void {
  started = false;
  identified = false;
  template = "/";
}
