import { Change } from "@/components/improve/change";
import type { Measure } from "@/components/improve/measures";
import { spreadRows, type SpreadColumn } from "@/components/improve/spread-column";
import { SpreadPlot } from "@/components/improve/spread-plot";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import type { ChartTooltipRow } from "@/components/ui/tooltip";
import { changesText, type HistoryEntry } from "@/lib/benchmark-history";
import { change } from "@/lib/improve";

// One measure of a benchmark task over its history (docs/spec/benchmarks.md, The Benchmarks view), the same card for
// every measure: its newest value and its change, then a column per version of what ran (`SpreadPlot`), with the number
// of what changed before it, as the History under the charts numbers it.

const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

const countOf = ({ point }: HistoryEntry) => `${String(point.succeeded)} of ${String(point.runs)}`;

function tipRows(entry: HistoryEntry, measure: Measure): ChartTooltipRow[] {
  const spread = measure.spread(entry.point);
  if (!spread) return [{ key: "median", label: "Median", value: "—" }];
  if (measure.id === "succeeded")
    return [{ key: "median", label: "Succeeded", value: countOf(entry) }];
  return spreadRows(spread, measure.format);
}

function column(entry: HistoryEntry, measure: Measure): SpreadColumn {
  return {
    key: String(entry.point.id),
    spread: measure.spread(entry.point),
    date: dateFormat.format(new Date(entry.point.created_at)),
    mark: entry.number,
    title: changesText(entry.changes),
    rows: tipRows(entry, measure),
  };
}

export function MeasureChart({
  entries,
  measure,
}: {
  /** The task's timeline, oldest first. */
  entries: readonly HistoryEntry[];
  measure: Measure;
}) {
  const known = entries.filter((entry) => measure.spread(entry.point));
  const last = known.at(-1);
  if (!last) return null;
  const median = (entry: HistoryEntry | undefined) => entry && measure.spread(entry.point)?.median;
  const id = `measure-${measure.id}`;
  return (
    <Surface padding="compact" className="min-w-0">
      <section aria-labelledby={id} className="flex flex-col gap-1">
        <Heading id={id} level="label">
          {measure.label}
        </Heading>
        <p className="flex flex-wrap items-baseline gap-x-2">
          <span className="font-mono text-lg font-bold">
            {measure.id === "succeeded" ? countOf(last) : measure.format.value(median(last) ?? 0)}
          </span>
          {measure.id !== "succeeded" && (
            <Change fraction={change(median(known.at(-2)), median(last))} better={measure.better} />
          )}
        </p>
        <SpreadPlot
          shown={entries.map((entry) => column(entry, measure))}
          label={measure.label}
          format={measure.format}
        />
      </section>
    </Surface>
  );
}
