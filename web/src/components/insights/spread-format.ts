import { formatCompactUsd, formatDuration, formatUsd } from "@/lib/format";
import { niceScale } from "@/lib/trend-chart";

// What a `SpreadChart` measures (`spread-chart.tsx`): its y scale, the labels of its gridlines and how its tooltip
// writes a value. Durations for the time charts, dollars for the cost charts.

export interface SpreadFormat {
  /** The y scale up to `largest`: its top, its gridlines and their labels. */
  scale: (largest: number) => { top: number; ticks: number[]; format: (value: number) => string };
  /** A value in the tooltip. */
  value: (value: number) => string;
}

const UNITS = [
  { seconds: 86_400, suffix: "d" },
  { seconds: 3600, suffix: "h" },
  { seconds: 60, suffix: "m" },
  { seconds: 1, suffix: "s" },
];

/** A y scale in the largest unit the top reaches, so its gridlines read "2h", "4h" rather than "7200s". */
function durationScale(largest: number) {
  const unit = UNITS.find((candidate) => largest >= candidate.seconds) ?? {
    seconds: 60,
    suffix: "m",
  };
  const { top, ticks } = niceScale(largest / unit.seconds);
  return {
    top: top * unit.seconds,
    ticks: ticks.map((tick) => tick * unit.seconds),
    format: (value: number) =>
      `${String(Math.round((value / unit.seconds) * 10) / 10)}${unit.suffix}`,
  };
}

/** A gridline's dollars: whole dollars without cents, compact from $1,000 (`$1.5K`). */
export function formatUsdTick(value: number): string {
  if (value >= 1000) return formatCompactUsd(value);
  return Number.isInteger(value) ? `$${String(value)}` : formatUsd(value);
}

export const DURATION: SpreadFormat = { scale: durationScale, value: formatDuration };

export const DOLLARS: SpreadFormat = {
  scale: (largest) => ({ ...niceScale(largest), format: formatUsdTick }),
  value: formatUsd,
};
