import { RANGE_LABELS } from "@/lib/insights";
import { INSIGHTS_KEYS, type RunsSearch } from "@/lib/runs-search";

// The "From Insights" chips (`FromInsights`): the filters an Insights link set, named, each removable.

export type ChipKey = (typeof INSIGHTS_KEYS)[number] | "workflow";

const LABELS: Record<ChipKey, string> = {
  workflow: "Workflow",
  version: "Version",
  range: "Range",
  day: "Day",
  ended_day: "Ended on",
  cost_day: "Cost on",
  stage: "Stage",
  attempts: "Attempts",
  min_attempts: "Attempts at least",
  max_attempts: "Attempts at most",
  failed_stage: "Failed at stage",
  needed_person: "Needed a person",
  merge: "Merge",
  bucket: "Outcome",
  merged: "Merged",
  sort: "Sorted by",
};

/** The range's label when it counts another time than the creation, in the words of that time's day. */
const RANGE_TIME_LABELS = { ended: "Ended in", cost: "Cost in" } as const;

const OUTCOMES: Record<string, string> = {
  auto_merged: "Auto merged",
  human_review: "Human review",
  other: "Other",
  failed: "Failed",
  cost: "Cost",
  duration: "Duration",
  person: "Human action",
  no_person: "No human action",
};

export interface InsightsChip {
  key: ChipKey;
  label: string;
  value: string;
}

function labelOf(key: ChipKey, search: RunsSearch): string {
  return key === "range" && search.range_time ? RANGE_TIME_LABELS[search.range_time] : LABELS[key];
}

function shown(key: ChipKey, search: RunsSearch): string | undefined {
  const value = search[key];
  if (value === undefined) return undefined;
  if (Array.isArray(value)) return value.join(", ");
  if (key === "version") return `v${String(value)}`;
  if (key === "range" && search.range) return RANGE_LABELS[search.range];
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return OUTCOMES[String(value)] ?? String(value);
}

/** The chips of the filters an Insights link set, in its order; none when it set none (the workflow alone is none). */
export function insightsChips(search: RunsSearch): InsightsChip[] {
  if (!INSIGHTS_KEYS.some((key) => search[key] !== undefined)) return [];
  return (["workflow", ...INSIGHTS_KEYS] as const).flatMap((key) => {
    const value = shown(key, search);
    return value === undefined ? [] : [{ key, label: labelOf(key, search), value }];
  });
}

/** The search without the chip's filter, and what has no meaning without it (attempts need a stage, a version a workflow, `range_time` a range). */
export function withoutChip(search: RunsSearch, key: ChipKey): RunsSearch {
  const dropped: (keyof RunsSearch)[] = [key, "page"];
  if (key === "stage") dropped.push("attempts", "min_attempts", "max_attempts");
  if (key === "range") dropped.push("range_time");
  if (key === "workflow") dropped.push("version");
  return Object.fromEntries(
    Object.entries(search).filter(([name]) => !dropped.includes(name as keyof RunsSearch)),
  );
}
