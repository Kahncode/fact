import type { Schemas } from "@/api/client";

// What the Improve tab's views compute from the API's numbers (docs/spec/experiments.md): a change
// between two medians, the marks of a benchmark timeline, and the first messages of the AI edits it opens.

type Point = Schemas["PointOut"];
type Experiment = Schemas["ExperimentOut"];
type Arm = Schemas["ArmSummary"];

/** The relative change from `before` to `after`, as a fraction; undefined when either is unknown or `before` is 0. */
export function change(
  before: number | null | undefined,
  after: number | null | undefined,
): number | undefined {
  if (before === null || before === undefined || after === null || after === undefined) {
    return undefined;
  }
  if (before === 0) return undefined;
  return (after - before) / before;
}

/** A change as people read it: `+22%`, `−9%`, `0%` (a true minus sign). */
export function formatChange(fraction: number): string {
  const percent = Math.round(fraction * 100);
  if (percent === 0) return "0%";
  return percent > 0 ? `+${String(percent)}%` : `−${String(-percent)}%`;
}

/** A short SHA or config version: its first 7 characters. */
export function shortVersion(version: string): string {
  return version.slice(0, 7);
}

/** A point's runtime versions, each as one tag's words: `claude-code 2.4.1 · opus-5-5`. */
export function runtimeLabels(point: Point): string[] {
  return (point.runtime_versions ?? []).map((runtime) =>
    [runtime.harness, runtime.harness_version, runtime.served_model].filter(Boolean).join(" "),
  );
}

/** A mark on a benchmark timeline: before point `index`, something changed (`label` says what). */
export interface TimelineMark {
  index: number;
  label: string;
}

/** What changed behind the harness from `before` to `point`: the harness version, else the served model. */
function runtimeChange(before: Point, point: Point): string {
  const was = before.runtime_versions?.[0];
  const now = point.runtime_versions?.[0];
  if (!now) return "runtime";
  if (now.harness_version !== was?.harness_version) {
    return [now.harness, now.harness_version].filter(Boolean).join(" ");
  }
  return now.served_model ?? "runtime";
}

function runtimeKey(point: Point): string {
  return runtimeLabels(point).sort().join(", ");
}

/**
 * Where a benchmark task's points changed what they ran: a config version, a fact version, a harness version or a
 * served model, one mark per point that differs from the one before it, naming the first change it sees.
 */
export function timelineMarks(points: readonly Point[]): TimelineMark[] {
  const marks: TimelineMark[] = [];
  points.forEach((point, index) => {
    const before = points[index - 1];
    if (!before) return;
    if (point.config_version !== before.config_version) {
      marks.push({ index, label: `config ${shortVersion(point.config_version)}` });
    } else if (point.fact_version !== before.fact_version) {
      marks.push({ index, label: `fact ${point.fact_version}` });
    } else if (
      (point.runtime_versions ?? []).length > 0 &&
      runtimeKey(point) !== runtimeKey(before)
    ) {
      marks.push({ index, label: runtimeChange(before, point) });
    }
  });
  return marks;
}

/** A benchmark task's comparisons: each experiment some point forced a variant of, in the order first met. */
export function comparisons(points: readonly Point[]): string[] {
  return [...new Set(points.flatMap((point) => (point.experiment ? [point.experiment] : [])))];
}

/** The first message of New experiment's AI edit: what the agent writes, the person filling in the change. */
export const NEW_EXPERIMENT_PROMPT = `Add an experiment to this project: <the change to try>.

Declare it under experiments in .fact/project.yaml with a description (what is tried, what would count as a win, \
what to watch), its variants and the scorers to run on its exposed runs, and branch on it with \
self.experiment(name) where the workflow code takes the variant.`;

/** The first message of New scorer's AI edit. */
export const NEW_SCORER_PROMPT = `Add a scorer to this project: <what it scores>.

Write it in .fact/scorers/<name>.py, marked @fact.sdk.scorer(name, sample=0, batch=10): a Script for static \
analysis, an Agent judging with a rubric in .fact/prompts/, or both, returning the scores of each run it is given.`;

/** What Ship asks of an agent, as the API's own seed does (`fact.api.experiment_edits`). */
export function shipMessage(name: string, variant: string): string {
  return `Ship experiment \`${name}\` of this project: keep its variant \`${variant}\` as the project's code. In \
\`.fact/\`, make the code of the \`${variant}\` branch the only path wherever it calls \
\`self.experiment("${name}")\` (remove the call, the default's path and any other variant's), then remove \
\`${name}\` from \`experiments\` in \`.fact/project.yaml\`.`;
}

/** What Stop asks of an agent, as the API's own seed does (`fact.api.experiment_edits`). */
export function stopMessage(name: string): string {
  return `Stop experiment \`${name}\` of this project: remove every branch on \`self.experiment("${name}")\` from \
\`.fact/\`, keeping the default's path as the code was before the experiment, and remove \`${name}\` from \
\`experiments\` in \`.fact/project.yaml\`. A file of \`.fact/\` that overrides a base's file at its path and no \
longer differs from the base's once the branch is gone is removed, so the project takes the base's again.`;
}

export const DEFAULT_ARM = "default";

/** Fewer exposed runs than this in an arm, and its medians say nothing yet. */
export const TOO_FEW = 5;

/** Each arm's share of the runs: the default takes what the variants leave. */
export function armShares(experiment: Experiment): { arm: string; share: number }[] {
  const variants = Object.entries(experiment.variants);
  const taken = variants.reduce((sum, [, share]) => sum + share, 0);
  return [
    { arm: DEFAULT_ARM, share: Math.max(0, 1 - taken) },
    ...variants.map(([arm, share]) => ({ arm, share })),
  ];
}

/** The default arm and the first variant's, as the analysis compares them. */
export function comparedArms(experiment: Experiment): {
  base: Arm | undefined;
  variant: Arm | undefined;
} {
  const base = experiment.arms.find((arm) => arm.variant === DEFAULT_ARM);
  const variant = experiment.arms.find((arm) => arm.variant !== DEFAULT_ARM);
  return { base, variant };
}
