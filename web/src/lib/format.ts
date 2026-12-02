// Shared formats (docs/spec/11-ui-and-notifications.md, Shared patterns): USD with 2 decimals, relative times.

const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** The text with its first letter capitalized, to start a sentence. */
export function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** `$1.42` from the API's decimal string (or a number). */
export function formatUsd(value: string | number): string {
  return usd.format(Number(value));
}

const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

const UNITS: readonly (readonly [Intl.RelativeTimeFormatUnit, number])[] = [
  ["year", 365 * 86_400],
  ["month", 30 * 86_400],
  ["week", 7 * 86_400],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

/** "just now", "5 minutes ago", "yesterday", "in 2 hours": the largest whole unit that fits. */
export function formatRelative(date: Date, now: Date): string {
  const seconds = (date.getTime() - now.getTime()) / 1000;
  const size = Math.abs(seconds);
  if (size < 45) {
    return "just now";
  }
  const [unit, unitSeconds] = UNITS.find(([, length]) => size >= length) ?? ["minute", 60];
  return relative.format(Math.round(seconds / unitSeconds), unit);
}

const exact = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" });

/** The exact time, in the local time zone, shown on hover. */
export function formatExact(date: Date): string {
  return exact.format(date);
}

const ZONED = /(Z|[+-]\d\d:?\d\d)$/;

/** A time from the API. The API's times are UTC; one stored without its zone (SQLite drops it) is UTC too. */
export function apiDate(value: string): Date {
  return new Date(ZONED.test(value) ? value : `${value}Z`);
}

/** Seconds from `start` to `end` (an API time each), or to `now` while it has not ended; null before it starts. */
export function elapsedSeconds(
  start: string | null | undefined,
  end: string | null | undefined,
  now: Date,
): number | null {
  if (!start) return null;
  const to = end ? apiDate(end) : now;
  return Math.max(0, (to.getTime() - apiDate(start).getTime()) / 1000);
}

/** "45s", "3m 05s", "2h 10m", "3d 4h": the two largest units of a duration in seconds. */
export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const days = Math.floor(seconds / 86_400);
  const hours = Math.floor((seconds % 86_400) / 3_600);
  const minutes = Math.floor((seconds % 3_600) / 60);
  const secs = seconds % 60;
  if (days > 0) {
    return `${String(days)}d ${String(hours)}h`;
  }
  if (hours > 0) {
    return `${String(hours)}h ${String(minutes).padStart(2, "0")}m`;
  }
  if (minutes > 0) {
    return `${String(minutes)}m ${String(secs).padStart(2, "0")}s`;
  }
  return `${String(secs)}s`;
}

/** Wall time of every run of the task, ticking while one is open: the one figure the task page's header and sidebar share. */
export function taskRunSeconds(
  runs: readonly { started_at: string | null; ended_at?: string | null }[],
  now: Date,
): number {
  return runs.reduce(
    (sum, run) => sum + (elapsedSeconds(run.started_at, run.ended_at, now) ?? 0),
    0,
  );
}
