// The geometry of the Insights trend charts (`components/insights/cost-chart.tsx`, `actions-chart.tsx`): drawn at
// the plot's measured width, one column per UTC day, so marks and labels keep their shape.

const RADIUS = 4;

/** A y scale: its top and the gridlines' values from 0, in 3 to 5 round steps; whole steps when `whole`. */
export function niceScale(largest: number, whole = false): { top: number; ticks: number[] } {
  if (largest <= 0) return { top: whole ? 2 : 1, ticks: whole ? [0, 1, 2] : [0, 0.5, 1] };
  const raw = largest / 4;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(
    whole ? 1 : 0,
    [1, 2, 2.5, 5, 10]
      .map((m) => m * magnitude)
      .find((s) => s >= raw && (!whole || Number.isInteger(s))) ?? 10 * magnitude,
  );
  const top = Math.ceil(largest / step) * step;
  return {
    top,
    ticks: Array.from({ length: Math.round(top / step) + 1 }, (_, index) => index * step),
  };
}

/** Each value's mean over it and up to `window - 1` values before it. */
export function rollingAverage(values: readonly number[], window = 7): number[] {
  return values.map((_, index) => {
    const span = values.slice(Math.max(0, index - window + 1), index + 1);
    return span.reduce((sum, value) => sum + value, 0) / span.length;
  });
}

/** The days a date label goes under: every `every` days from the first, and the last, never crowding it. */
export function weekTicks(count: number, every = 7): number[] {
  const ticks = Array.from({ length: Math.ceil(count / every) }, (_, index) => index * every);
  if (count > 1 && ticks.at(-1) !== count - 1) {
    if ((ticks.at(-1) ?? 0) > count - 1 - every / 2) ticks.pop();
    ticks.push(count - 1);
  }
  return ticks;
}

/** Whole weeks between date labels, enough for each label's width at this column width. */
export function labelEvery(slot: number, labelWidth = 64): number {
  return 7 * Math.max(1, Math.ceil(labelWidth / (slot * 7)));
}

/** The plot's columns: a left gutter for the y labels, a right one for end labels, a slot per day. */
export interface Columns {
  width: number;
  left: number;
  right: number; // where the plot ends
  slot: number;
  x: (index: number) => number; // a column's left edge
  cx: (index: number) => number; // its center
}

export function columns(
  width: number,
  count: number,
  gutters: { left: number; right: number },
): Columns {
  const right = width - gutters.right;
  const slot = (right - gutters.left) / Math.max(1, count);
  const x = (index: number) => gutters.left + index * slot;
  return { width, left: gutters.left, right, slot, x, cx: (index) => x(index) + slot / 2 };
}

/** A step line through the values, flat across each day's column. */
export function stepLine(
  values: readonly number[],
  at: Columns,
  y: (value: number) => number,
): string {
  const steps = values.map(
    (value, index) =>
      `${index === 0 ? `M ${String(at.x(0))}` : "V"} ${String(y(value))} H ${String(at.x(index + 1))}`,
  );
  return steps.join(" ");
}

/** A bar hanging from `y`, its bottom corners rounded (the mirror of `topRounded`). */
export function bottomRounded(x: number, y: number, width: number, height: number): string {
  const r = Math.min(RADIUS, width / 2, height);
  return [
    `M ${String(x)} ${String(y)}`,
    `V ${String(y + height - r)}`,
    `Q ${String(x)} ${String(y + height)} ${String(x + r)} ${String(y + height)}`,
    `H ${String(x + width - r)}`,
    `Q ${String(x + width)} ${String(y + height)} ${String(x + width)} ${String(y + height - r)}`,
    `V ${String(y)}`,
    "Z",
  ].join(" ");
}
