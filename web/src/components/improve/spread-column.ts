import type { Schemas } from "@/api/client";
import type { SpreadFormat } from "@/components/insights/spread-format";
import type { ChartTooltipRow } from "@/components/ui/tooltip";

// A column of the Improve tab's median and band plot (`spread-plot.tsx`), and its tooltip's rows.

type Spread = Schemas["PointSpread"];

export interface SpreadColumn {
  key: string;
  /** Its runs' median, lowest and highest; null without any: the line passes over it. */
  spread: Spread | null;
  /** Its date, as the axis writes it. */
  date: string;
  /** A number over the column, for something that changed there. */
  mark?: number | undefined;
  /** Its tooltip's title and rows. */
  title: string;
  rows: ChartTooltipRow[];
}

/** A spread's tooltip rows, its values written by `format`. */
export function spreadRows(spread: Spread, format: SpreadFormat): ChartTooltipRow[] {
  return [
    { key: "median", swatch: "bg-sage-ink", label: "Median", value: format.value(spread.median) },
    {
      key: "spread",
      swatch: "bg-sage/40",
      label: "Lowest to highest",
      value: `${format.value(spread.low)} – ${format.value(spread.high)}`,
    },
    { key: "runs", label: "Runs", value: spread.count },
  ];
}
