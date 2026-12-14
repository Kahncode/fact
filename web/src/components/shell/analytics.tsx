import { useQuery } from "@tanstack/react-query";
import { useRouterState } from "@tanstack/react-router";
import { useEffect } from "react";

import { sessionQuery, versionQuery } from "@/api/queries";
import { routeTemplate, sendPageview, startAnalytics } from "@/lib/analytics";

/**
 * The UI's product analytics (`@/lib/analytics`): once the factory's telemetry and who is signed in are known, PostHog
 * starts (with a key only) and each page sends one pageview, by its route template. It renders nothing.
 */
export function Analytics() {
  const telemetry = useQuery(versionQuery).data?.telemetry;
  // signed out (a public project's visitor, the login page), the API refuses the session: no retry
  const session = useQuery({ ...sessionQuery, retry: false });
  const userId = session.isSuccess
    ? (session.data.user_id ?? null)
    : session.isError
      ? null
      : undefined;
  const on = Boolean(telemetry?.posthog_api_key) && userId !== undefined;
  const path = useRouterState({ select: (state) => state.matches.at(-1)?.fullPath });
  useEffect(() => {
    if (telemetry && userId !== undefined) startAnalytics(telemetry, userId);
  }, [telemetry, userId]);
  useEffect(() => {
    if (on && path !== undefined) sendPageview(routeTemplate(path));
  }, [on, path]);
  return null;
}
