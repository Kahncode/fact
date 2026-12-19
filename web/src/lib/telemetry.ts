/**
 * Whether this UI may report to the services the API names (Sentry, PostHog). The dev server on the hosted factory's
 * data (`vite.hosted.ts`, mode `hosted`) may not: that API names production's, and a UI being changed is not it.
 */
export function mayReport(): boolean {
  return import.meta.env.MODE !== "hosted";
}
