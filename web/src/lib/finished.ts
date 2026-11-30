// The Finished list's windows (docs/spec/11-ui-and-notifications.md, Home): today, the last 3 or 7 UTC days, today
// included, as the Insights ranges count days.

export const FINISHED_WINDOWS = ["1d", "3d", "7d"] as const;
export type FinishedWindow = (typeof FINISHED_WINDOWS)[number];
export const WINDOW_LABELS: Record<FinishedWindow, string> = {
  "1d": "Today",
  "3d": "3 days",
  "7d": "7 days",
};
const WINDOW_DAYS: Record<FinishedWindow, number> = { "1d": 1, "3d": 3, "7d": 7 };

/** The window's start: the UTC midnight that makes it its number of whole UTC days, today included. */
export function windowStart(window: FinishedWindow, now: Date): Date {
  const start = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  start.setUTCDate(start.getUTCDate() - (WINDOW_DAYS[window] - 1));
  return start;
}

/** A Home list's row that opens its task (`followRowLink`): clickable anywhere, as a table row is. */
export const ROW =
  "flex cursor-pointer flex-wrap items-baseline gap-x-3 gap-y-0.5 px-3 py-1.5 text-sm hover:bg-paper-sunken/50";
