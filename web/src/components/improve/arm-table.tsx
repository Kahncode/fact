import { useState } from "react";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { ArmChangeText } from "@/components/improve/experiment-parts";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { armChange, splitArms, successEstimate } from "@/lib/arm-change";
import { formatDuration, formatUsd } from "@/lib/format";
import { DEFAULT_ARM, formatScore, scoreLabel } from "@/lib/improve";
import type { Column } from "@/lib/table";

// An experiment's By arm table (docs/spec/experiments.md, Experiments): the runs that succeeded, each built-in measure
// and each score, a column per arm: the median of its exposed runs, and under a variant's its change from the default
// arm, once the runs tell them apart (`armChange`). Whole, or split by work type or by complexity, each sort of task
// under its own heading.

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
  better: "lower" | "higher" | "unknown";
  format: (value: number) => string;
  values: Record<string, Estimate | undefined>; // by arm
}

const formatShare = (value: number) => `${String(Math.round(value * 100))}%`;

/** The estimates of each arm under `group`: whole, or one work type's or complexity's. */
function estimates(arm: Arm, split: Split, group: string): Record<string, Estimate> {
  if (split === "all") {
    const succeeded = successEstimate(arm);
    return { ...arm.measures, ...arm.scores, ...(succeeded && { succeeded }) };
  }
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
    const row = (id: string, label: string, better: Row["better"], format: Row["format"]): Row => ({
      id: `${group}:${id}`,
      group: better === "unknown" && split === "all" ? "Scores" : group,
      label,
      better,
      format,
      values: Object.fromEntries(arms.map((arm) => [arm.variant, of[arm.variant]?.[id]])),
    });
    return [
      row("succeeded", "Succeeded", "higher", formatShare),
      ...MEASURES.map((measure) => row(measure.id, measure.label, "lower", measure.format)),
      ...scores.map((name) => row(name, scoreLabel(name), "unknown", formatScore)),
    ].filter((each) => Object.values(each.values).some(Boolean));
  });
}

function ArmValue({ row, arm }: { row: Row; arm: string }) {
  const value = row.values[arm];
  if (!value) return "—";
  return (
    <span className="inline-flex flex-col items-end max-lg:flex-row max-lg:items-baseline max-lg:gap-1.5">
      {row.format(value.median)}
      {arm !== DEFAULT_ARM && (
        <ArmChangeText
          reading={armChange(row.values[DEFAULT_ARM], value)}
          better={row.better}
          format={row.format}
        />
      )}
    </span>
  );
}

function columns(arms: readonly Arm[]): Column<Row>[] {
  const { base, variants } = splitArms(arms);
  return [
    { id: "measure", header: "Measure", cell: (row) => row.label, item: "title" },
    ...[...(base ? [base] : []), ...variants].map(({ variant: arm }, index): Column<Row> => ({
      id: `arm-${arm}`,
      header: arm,
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (row) => <ArmValue row={row} arm={arm} />,
      item: index,
      itemCell: (row) => (
        <span className="inline-flex items-baseline gap-1.5">
          {arm} <ArmValue row={row} arm={arm} />
        </span>
      ),
    })),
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
          className="overflow-x-auto"
        />
      }
    >
      <DataTable
        label="By arm"
        columns={columns(arms)}
        rows={shown}
        rowKey={(row) => row.id}
        group={(row) => row.group}
        minWidth="min-w-[32rem]"
      />
      <p className="mt-2 text-xs text-muted-foreground">
        The median of each arm&apos;s exposed runs. A change shows once each arm has 5 runs and
        their 90% intervals no longer overlap. Compare the arms on fixed tasks under Benchmarks.
      </p>
    </Section>
  );
}
