import { useState } from "react";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { Change } from "@/components/improve/benchmark-cells";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { formatDuration, formatUsd } from "@/lib/format";
import { change, DEFAULT_ARM } from "@/lib/improve";
import type { Column } from "@/lib/table";

// An experiment's By arm table (docs/spec/21-experiments-and-benchmarks.md, Experiments): each built-in measure and
// score, the median of each arm's exposed runs, and the change from the default arm to the variant with the variant's
// 90% interval; whole, or split by work type or by complexity, each sort of task under its own heading.

type Arm = Schemas["ArmSummary"];
type Estimate = Schemas["Estimate"];
type Split = "all" | "work_type" | "complexity";

const MEASURES: readonly { id: string; label: string; format: (value: number) => string }[] = [
  { id: "cost_usd", label: "Cost per run", format: formatUsd },
  { id: "machine_seconds", label: "Machine time", format: formatDuration },
  { id: "wall_seconds", label: "Wall time", format: formatDuration },
  { id: "human_wait_seconds", label: "Human wait", format: formatDuration },
  { id: "turns", label: "Turns", format: (value) => String(Math.round(value)) },
  { id: "steps", label: "Step attempts", format: (value) => String(Math.round(value)) },
  { id: "human_touches", label: "Human touches", format: (value) => String(Math.round(value)) },
];

interface Row {
  id: string;
  group: string;
  label: string;
  score: boolean;
  format: (value: number) => string;
  values: Record<string, Estimate | undefined>; // by arm
}

const scoreFormat = (value: number) => value.toFixed(2);

/** The estimates of each arm under `group`: whole, or one work type's or complexity's. */
function estimates(arm: Arm, split: Split, group: string): Record<string, Estimate> {
  if (split === "all") return { ...arm.measures, ...arm.scores };
  const by = split === "work_type" ? arm.by_work_type : arm.by_complexity;
  return by?.[group] ?? {};
}

function rows(arms: readonly Arm[], split: Split): Row[] {
  const groups =
    split === "all"
      ? ["Built in"]
      : [
          ...new Set(
            arms.flatMap((arm) =>
              Object.keys((split === "work_type" ? arm.by_work_type : arm.by_complexity) ?? {}),
            ),
          ),
        ];
  const scores = [...new Set(arms.flatMap((arm) => Object.keys(arm.scores ?? {})))].sort();
  return groups.flatMap((group) => {
    const of = Object.fromEntries(arms.map((arm) => [arm.variant, estimates(arm, split, group)]));
    const row = (id: string, label: string, score: boolean, format: Row["format"]): Row => ({
      id: `${group}:${id}`,
      group: score && split === "all" ? "Scores" : group,
      label,
      score,
      format,
      values: Object.fromEntries(arms.map((arm) => [arm.variant, of[arm.variant]?.[id]])),
    });
    return [
      ...MEASURES.map((measure) => row(measure.id, measure.label, false, measure.format)),
      ...scores.map((name) => row(name, name, true, scoreFormat)),
    ].filter((each) => Object.values(each.values).some(Boolean));
  });
}

function columns(arms: readonly Arm[]): Column<Row>[] {
  const variant = arms.find((arm) => arm.variant !== DEFAULT_ARM)?.variant;
  return [
    {
      id: "measure",
      header: "Measure",
      cell: (row) => <span className={row.score ? "font-mono" : undefined}>{row.label}</span>,
    },
    ...arms.map((arm): Column<Row> => ({
      id: `arm-${arm.variant}`,
      header: arm.variant,
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (row) => {
        const value = row.values[arm.variant];
        return value ? row.format(value.median) : "—";
      },
    })),
    {
      id: "change",
      header: "Change (90% interval)",
      hint: "From the default arm's median to the variant's; the interval is where the variant's median may be.",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (row) => {
        const base = row.values[DEFAULT_ARM];
        const other = variant ? row.values[variant] : undefined;
        if (!base || !other) return "—";
        return (
          <span className="inline-flex items-baseline gap-1.5">
            <Change fraction={change(base.median, other.median)} higherIsBetter={row.score} />
            <span className="text-xs text-muted-foreground">
              ({row.format(other.low)} … {row.format(other.high)})
            </span>
          </span>
        );
      },
    },
  ];
}

export function ArmTable({ arms }: { arms: readonly Arm[] }) {
  const [split, setSplit] = useState<Split>("all");
  const shown = rows(arms, split);
  return (
    <Section
      id="by-arm"
      title="By arm"
      actions={
        <Segmented
          label="Split"
          segments={[
            { id: "all", label: "All" },
            { id: "work_type", label: "By work type" },
            { id: "complexity", label: "By complexity" },
          ]}
          value={split}
          onChange={setSplit}
        />
      }
    >
      <DataTable
        label="By arm"
        columns={columns(arms)}
        rows={shown}
        rowKey={(row) => row.id}
        group={(row) => row.group}
        minWidth="min-w-[40rem]"
      />
      <p className="mt-2 text-xs text-muted-foreground">
        Counts exposed runs only. A benchmark comparison of the arms shows under Benchmarks, with
        Compare.
      </p>
    </Section>
  );
}
