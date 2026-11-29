// Shared formats (docs/spec/11-ui-and-notifications.md, Shared patterns): USD with 2 decimals, relative times.

const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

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
