import type { Schemas } from "@/api/client";
import { sentence } from "@/lib/format";

// What the Improve tab's views compute from the API's numbers (docs/spec/experiments.md): a change
// between two medians, a score's name in words, an experiment's arms, and what its buttons ask of the person's own agent. A
// benchmark task's history is in `benchmark-history.ts`, what tells two arms apart in `arm-change.ts`.

type Experiment = Schemas["ExperimentOut"];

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

const ACRONYMS: Record<string, string> = { ci: "CI", pr: "PR", prs: "PRs", ui: "UI", api: "API" };

/** A score's name in words, as every other measure reads: `code_quality` is "Code quality", `ci_fixes` "CI fixes". */
export function scoreLabel(name: string): string {
  const words = name.split("_").filter(Boolean);
  return sentence(words.map((word) => ACRONYMS[word] ?? word).join(" "));
}

const score = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

/** A score's value, at most two decimals: `0.79`, `120`. */
export function formatScore(value: number): string {
  return score.format(value);
}

/** A short SHA or config version: its first 7 characters. */
export function shortVersion(version: string): string {
  return version.slice(0, 7);
}

/** What New experiment's prompt asks of the person's own agent, the person filling in the change. */
export const NEW_EXPERIMENT_PROMPT = `Add an experiment to this project: <the change to try>.

Declare it under experiments in .fact/project.yaml with a description (what is tried, what would count as a win, \
what to watch), its variants and the scorers to run on its exposed runs, and branch on it with \
self.experiment(name) where the workflow code takes the variant.`;

/** What New scorer's prompt asks of it. */
export const NEW_SCORER_PROMPT = `Add a scorer to this project: <what it scores>.

Write it in .fact/scorers/<name>.py, marked @fact.sdk.scorer(name, sample=0, batch=10): a Script for static \
analysis, an Agent judging with a rubric in .fact/prompts/, or both, returning the scores of each run it is given.`;

/** What Ship asks of the person's own agent. */
export function shipMessage(name: string, variant: string): string {
  return `Ship experiment \`${name}\` of this project: keep its variant \`${variant}\` as the project's code. In \
\`.fact/\`, make the code of the \`${variant}\` branch the only path wherever it calls \
\`self.experiment("${name}")\` (remove the call, the default's path and any other variant's), then remove \
\`${name}\` from \`experiments\` in \`.fact/project.yaml\`.`;
}

/** What Try on live runs asks of the person's own agent. */
export function tryLiveMessage(name: string, variant: string): string {
  return `Try variant \`${variant}\` of experiment \`${name}\` of this project on live runs: in \
\`.fact/project.yaml\`, give it a share of the runs under \`experiments\`, and leave the rest to the default. Tell me \
which share you propose, and how long it takes to tell them apart, before you change it.`;
}

/** What Drop asks of the person's own agent. */
export function dropMessage(name: string): string {
  return `Drop experiment \`${name}\` of this project: remove every branch on \`self.experiment("${name}")\` from \
\`.fact/\`, keeping the default's path as the code was before the experiment, and remove \`${name}\` from \
\`experiments\` in \`.fact/project.yaml\`. A file of \`.fact/\` that overrides a base's file at its path and no \
longer differs from the base's once the branch is gone is removed, so the project takes the base's again.`;
}

export const DEFAULT_ARM = "default";

/** Each arm's share of the runs: the default takes what the variants leave. */
export function armShares(experiment: Experiment): { arm: string; share: number }[] {
  const variants = Object.entries(experiment.variants);
  const taken = variants.reduce((sum, [, share]) => sum + share, 0);
  return [
    { arm: DEFAULT_ARM, share: Math.max(0, 1 - taken) },
    ...variants.map(([arm, share]) => ({ arm, share })),
  ];
}
