import type { Schemas } from "@/api/client";
import { dayLabel } from "@/lib/day-chart";

// A workflow dashboard's versions and changes (docs/spec/11-ui-and-notifications.md, Workflow dashboard): which days a
// version covers (the charts keep the whole window and highlight them), where each version first ran on a chart, what
// changed from the version before, which stages are new within the window, and each number's change against the
// previous window or the previous version.

type Version = Schemas["VersionInsight"];
type StageInsight = Schemas["StageInsight"];

/** A UTC date, `2026-11-28`, of an API time. */
export function utcDay(at: string): string {
  return new Date(at).toISOString().slice(0, 10);
}

/** Whether a chart's day is one of the version's: from the day it first ran to the day it last ran. */
export function versionCovers(version: Version, day: string): boolean {
  return day >= utcDay(version.first_run_at) && day <= utcDay(version.last_run_at);
}

/** "Nov 20 – Nov 29", or one day. */
export function versionDays(version: Version): string {
  const first = utcDay(version.first_run_at);
  const last = utcDay(version.last_run_at);
  return first === last ? dayLabel(first) : `${dayLabel(first)} – ${dayLabel(last)}`;
}

/** What changed from the version before: "Added Checks · Removed Review"; empty for the first version. */
export function versionChanges(version: Version): string {
  const said = [
    version.added.length > 0 && `Added ${version.added.map((stage) => stage.label).join(", ")}`,
    version.removed.length > 0 &&
      `Removed ${version.removed.map((stage) => stage.label).join(", ")}`,
  ].filter(Boolean);
  return said.join(" · ");
}

/** A version line of a chart: the version and the day it first ran, when that day is in the chart's window. */
export interface VersionLine {
  number: number;
  index: number;
}

export function versionLines(
  versions: readonly Version[],
  days: readonly { day: string }[],
): VersionLine[] {
  return versions.flatMap((version) => {
    const index = days.findIndex((entry) => entry.day === utcDay(version.first_run_at));
    return index < 0 ? [] : [{ number: version.number, index }];
  });
}

/** The version a stage first appeared in, when that version first ran within the window ("new in v<n>"). */
export function newIn(
  stage: StageInsight,
  versions: readonly Version[],
  from: string,
): number | null {
  if (!stage.first_version || stage.first_version === 1) return null;
  const version = versions.find((candidate) => candidate.number === stage.first_version);
  return version && Date.parse(version.first_run_at) >= Date.parse(from) ? version.number : null;
}

/** Each number's change, worded for its format; null when there is nothing to compare. */
export type ChangeFormat = "count" | "share" | "ratio" | "relative";

const signed = new Intl.NumberFormat("en-US", {
  signDisplay: "exceptZero",
  maximumFractionDigits: 1,
});
const signedPercent = new Intl.NumberFormat("en-US", {
  style: "percent",
  signDisplay: "exceptZero",
  maximumFractionDigits: 0,
});

export function formatChange(
  current: number | null | undefined,
  previous: number | null | undefined,
  format: ChangeFormat,
): string | null {
  if (current === null || current === undefined || previous === null || previous === undefined) {
    return null;
  }
  const delta = current - previous;
  if (format === "count" || format === "ratio") return signed.format(delta);
  if (format === "share") return `${signed.format(Math.round(delta * 100))} pts`;
  if (previous === 0) return delta === 0 ? "0%" : null;
  return signedPercent.format(delta / previous);
}
