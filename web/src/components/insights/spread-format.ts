import { formatCompactUsd, formatDuration, formatUsd } from "@/lib/format";
import { formatScore } from "@/lib/improve";
import { niceScale } from "@/lib/trend-chart";

// What a `SpreadChart` measures (`spread-chart.tsx`): its y scale, the labels of its gridlines and how its tooltip
// writes a value. Durations for the time charts, dollars for the cost charts; a share of the runs and a score for a
// benchmark task's (`improve/measure-chart.tsx`), each from 0 to its whole.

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

const formatShare = (value: number) => `${String(Math.round(value * 100))}%`;

/** A share of the runs: always 0% to 100%, so one failed run of three looks like what it is. */
export const SHARE: SpreadFormat = {
  scale: () => ({ top: 1, ticks: [0, 0.5, 1], format: formatShare }),
  value: formatShare,
};

/** A score: from 0 to 1 while every value is within it, as a judge's is, else as high as it goes (lines, files). */
export const SCORE: SpreadFormat = {
  scale: (largest) => ({
    ...(largest <= 1 ? { top: 1, ticks: [0, 0.5, 1] } : niceScale(largest)),
    format: formatScore,
  }),
  value: formatScore,
};
