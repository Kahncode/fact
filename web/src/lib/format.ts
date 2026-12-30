// Shared formats (docs/design/patterns.md, Shared patterns): USD with 2 decimals, relative times.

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

/** `$1.42` from the API's decimal string (or a number); a cost under a cent is `<$0.01`, never the `$0.00` of none. */
export function formatUsd(value: string | number): string {
  const amount = Number(value);
  return amount > 0 && amount < 0.01 ? "<$0.01" : usd.format(amount);
}

const count = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

/** `1,234,567`: a number in full, the exact value a compact figure's tooltip shows. */
export function formatCount(value: number): string {
  return count.format(value);
}

const COMPACT_UNITS = [
  [1e3, "K"],
  [1e6, "M"],
  [1e9, "B"],
] as const;

/** The tenths of `size` in the unit at `index` of `COMPACT_UNITS`. */
function tenthsOf(size: number, index: number): number {
  const [unit] = COMPACT_UNITS[index] ?? [1];
  return Math.round((size / unit) * 10);
}

/**
 * An aggregate figure shortened from 1,000 (docs/spec/ui-insights.md, Compact numbers): `999`, `1K`,
 * `1.2K`, `3.4M`, `5.6B`, at most one decimal and no trailing `.0`. A value that rounds up to 1,000 of a unit reads as
 * the next one (999,950 is `1M`, not `1000K`).
 */
export function formatCompact(value: number): string {
  const size = Math.abs(value);
  let index = COMPACT_UNITS.findLastIndex(([unit]) => size >= unit);
  if (index < 0) return count.format(value);
  let tenths = tenthsOf(size, index);
  if (tenths >= 10_000 && index < COMPACT_UNITS.length - 1) {
    index += 1;
    tenths = tenthsOf(size, index);
  }
  const suffix = COMPACT_UNITS[index]?.[1] ?? "";
  return `${value < 0 ? "-" : ""}${String(tenths / 10)}${suffix}`;
}

/** An aggregate cost: `$12.34` below $1,000, `$1.2K` from it (`formatCompact`); `formatUsd` is its exact value. */
export function formatCompactUsd(value: string | number): string {
  // in whole cents, so $999.996 (which would read $1,000.00) is compact too
  const cents = Math.round(Math.abs(Number(value)) * 100);
  if (cents < 100_000) return formatUsd(value);
  return `${Number(value) < 0 ? "-" : ""}$${formatCompact(cents / 100)}`;
}

/** A file's size: `812 B`, `12 KB`, `3.4 MB`, in units of 1,024 as the API counts its limits. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${String(bytes)} B`;
  const kilobytes = Math.round(bytes / 1024);
  if (kilobytes < 1024) return `${String(kilobytes)} KB`;
  return `${String(Math.round((bytes / 1024 / 1024) * 10) / 10)} MB`;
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

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

/** A date and time to the minute, in the local time zone and locale. */
export function formatDateTime(date: Date): string {
  return dateTime.format(date);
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
