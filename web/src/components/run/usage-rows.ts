import type { Schemas } from "@/api/client";
import { formatUsd } from "@/lib/format";
import { byRoute, costUnknown, fromStep, hasUsage, NONE, total, type Usage } from "@/lib/usage";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The rows of a run's usage, one per step attempt or one per harness and model: what the tables (`usage-tables.tsx`)
// and a narrow window's list (`usage-list.tsx`) both show.

export interface StepRow {
  id: string;
  usage: Usage;
  step?: Step;
  label: string;
}

export interface RouteRow {
  id: string;
  usage: Usage;
  /** What ran under the route where it differs from what was asked: the served models and harness versions. */
  ran: string | null;
}

function distinct(values: readonly (string | null | undefined)[]): string[] {
  return [...new Set(values.filter((value): value is string => Boolean(value)))];
}

/** The models served other than the one asked for, and the harness versions that ran, of a route's steps. */
function ranUnder(steps: readonly Step[]): string | null {
  const served = distinct(
    steps.filter((step) => step.served_model !== step.model).map((step) => step.served_model),
  );
  const versions = distinct(steps.map((step) => step.harness_version));
  const parts = [
    served.length > 0 ? `served ${served.join(", ")}` : null,
    versions.length > 0 ? `${steps[0]?.harness ?? "harness"} ${versions.join(", ")}` : null,
  ];
  const text = parts.filter(Boolean).join(" · ");
  return text || null;
}

/** A row's cost: `unknown` when its harness reported none; a total's adds the known ones and counts the others. */
export function usageCost(usage: Usage, isTotal: boolean): string {
  if (isTotal) {
    const known = formatUsd(usage.cost ?? 0);
    return usage.unknownCosts > 0 ? `${known} + ${String(usage.unknownCosts)} unknown` : known;
  }
  if (usage.cost === null) return costUnknown(usage) ? "unknown" : NONE;
  return formatUsd(usage.cost);
}

/** The run's steps with usage, in the order the API lists them. */
export function stepRows(run: Pick<Run, "steps" | "manifest">): StepRow[] {
  const labels = new Map((run.manifest ?? []).map((stage) => [stage.id, stage.label]));
  return run.steps
    .map((step) => ({ step, usage: fromStep(step) }))
    .filter(({ usage }) => hasUsage(usage))
    .map(({ step, usage }) => {
      const stage = labels.get(step.stage_id) ?? step.stage_id;
      const label = step.name && step.name !== step.stage_id ? `${stage} · ${step.name}` : stage;
      return { id: step.id, step, usage, label };
    });
}

/** The same steps summed per harness and model, in the order each first ran. */
export function routeRows(rows: readonly StepRow[]): RouteRow[] {
  return [...byRoute(rows.map((row) => row.usage)).entries()].map(([name, group]) => ({
    id: name,
    usage: total(group),
    ran: ranUnder(rows.flatMap((row) => (row.step && row.usage.route === name ? [row.step] : []))),
  }));
}
