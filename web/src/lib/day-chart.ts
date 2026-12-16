import { now as clockNow } from "@/lib/clock";

// The geometry the per-day charts share (`components/insights/day-charts.tsx`, and the trend charts' bars).

export const WIDTH = 720;
export const HEIGHT = 176; // the SVG is `h-44`: stretched only sideways
const RADIUS = 4;

const dayFormat = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

export function dayLabel(day: string): string {
  return dayFormat.format(new Date(`${day}T00:00:00Z`));
}

/** A per-day tooltip's title: the day, and `, so far` on the current UTC day, whose figures are not complete yet. */
export function dayTitle(day: string, now: Date = clockNow()): string {
  const today = now.toISOString().slice(0, 10);
  return day === today ? `${dayLabel(day)}, so far` : dayLabel(day);
}

export function topRounded(x: number, y: number, width: number, height: number): string {
  const r = Math.min(RADIUS, width / 2, height);
  return [
    `M ${String(x)} ${String(y + height)}`,
    `V ${String(y + r)}`,
    `Q ${String(x)} ${String(y)} ${String(x + r)} ${String(y)}`,
    `H ${String(x + width - r)}`,
    `Q ${String(x + width)} ${String(y)} ${String(x + width)} ${String(y + r)}`,
    `V ${String(y + height)}`,
    "Z",
  ].join(" ");
}
