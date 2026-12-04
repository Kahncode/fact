import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { StatTiles, type Tile } from "@/components/insights/stat-tiles";
import type { DrillScope } from "@/lib/drill";
import { formatDuration } from "@/lib/format";
import { formatDecimal, formatShare } from "@/lib/insights";
import { formatChange, type ChangeFormat } from "@/lib/workflow-versions";

// A workflow's headline numbers (docs/spec/11-ui-and-notifications.md, Workflow dashboard), in plain words: runs, the
// share that succeeded, median total time (start to end, every wait included), median machine time (while its steps
// run), average cost per run (marked when some runs reported no cost) and attempts per stage, each with its change
// against the previous window of the same length, or against the previous version when a version is picked.

type Headline = Schemas["Headline"];
type Figures = Schemas["Figures"];

interface Figure {
  label: string;
  value: (figures: Figures) => ReactNode;
  number: (figures: Figures) => number | null;
  format: ChangeFormat;
}

const seconds = (value: number | null) => (value === null ? "—" : formatDuration(value));

const FIGURES: Figure[] = [
  {
    label: "Runs",
    value: (f) => <CompactNumber value={f.runs} />,
    number: (f) => f.runs,
    format: "count",
  },
  {
    label: "Succeeded",
    value: (f) => formatShare(f.success_rate),
    number: (f) => f.success_rate,
    format: "share",
  },
  {
    label: "Median total time",
    value: (f) => seconds(f.median_total_seconds),
    number: (f) => f.median_total_seconds,
    format: "relative",
  },
  {
    label: "Median machine time",
    value: (f) => seconds(f.median_machine_seconds),
    number: (f) => f.median_machine_seconds,
    format: "relative",
  },
  {
    label: "Average cost per run",
    value: (f) =>
      f.cost_per_run_usd === null ? (
        "—"
      ) : (
        <CompactNumber value={f.cost_per_run_usd} usd suffix={f.cost_unknown_runs > 0 ? "+" : ""} />
      ),
    number: (f) => (f.cost_per_run_usd === null ? null : Number(f.cost_per_run_usd)),
    format: "relative",
  },
  {
    label: "Attempts per stage",
    value: (f) => formatDecimal(f.attempts_per_stage),
    number: (f) => f.attempts_per_stage,
    format: "ratio",
  },
];

function note(figure: Figure, headline: Headline, against: string) {
  const change = headline.previous
    ? formatChange(figure.number(headline), figure.number(headline.previous), figure.format)
    : null;
  const unknown =
    figure.label === "Average cost per run" && headline.cost_unknown_runs > 0
      ? `${String(headline.cost_unknown_runs)} ${headline.cost_unknown_runs === 1 ? "run" : "runs"} with unknown cost`
      : null;
  return (
    <>
      {change === null ? (
        "—"
      ) : (
        <span className="font-mono font-semibold text-foreground">{change}</span>
      )}{" "}
      {against}
      {unknown && <span className="block">{unknown}</span>}
    </>
  );
}

export function HeadlineNumbers({
  headline,
  against,
  scope,
}: {
  headline: Headline;
  /** What the changes compare with: "vs previous 30 days", "vs v1". */
  against: string;
  /** The workflow, version and range the Runs tile links to. */
  scope: DrillScope;
}) {
  const tiles: Tile[] = FIGURES.map((figure) => ({
    label: figure.label,
    value: figure.value(headline),
    note: note(figure, headline, against),
    // only Runs counts runs; the other figures are shares, medians and averages of them
    ...(figure.label === "Runs" && { drill: scope }),
  }));
  return <StatTiles tiles={tiles} />;
}
