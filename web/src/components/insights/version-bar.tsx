import type { ReactNode } from "react";

import { Select } from "@/components/ui/select";
import type { Schemas } from "@/api/client";
import { CloseButton } from "@/components/ui/close-button";
import { cn } from "@/lib/utils";
import { versionChanges, versionDays } from "@/lib/workflow-versions";

// The version bar of a workflow's dashboard (docs/spec/11-ui-and-notifications.md, Workflow dashboard): above the
// headline numbers, pinned to the top of the window while the page scrolls. A picker of every version or one; with one
// picked it is highlighted and says which days and how many runs the version covers and what changed, with a close
// button back to every version. The range switch sits at its right (`ranges`), so it follows the page too; the
// project overview, which has no version, pins `RangeBar` (the same bar with only the range) instead.

type Version = Schemas["VersionInsight"];

const EVERY = "";

function Picked({ number, version }: { number: number; version: Version | undefined }) {
  if (!version) {
    return <span className="text-sm text-muted-foreground">No run of v{number} in this range</span>;
  }
  const changes = versionChanges(version);
  return (
    <p className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
      <span>{versionDays(version)}</span>
      <span>
        <span className="font-mono font-bold">{version.runs}</span>{" "}
        {version.runs === 1 ? "run" : "runs"}
      </span>
      <span className="text-muted-foreground">
        {changes || (version.number === 1 ? "The first version" : "No stage added or removed")}
      </span>
    </p>
  );
}

export function VersionBar({
  versions,
  picked,
  onPick,
  ranges,
}: {
  versions: readonly Version[];
  picked: number | undefined;
  /** Picks a version, or every version (undefined). */
  onPick: (version: number | undefined) => void;
  /** The time range switch, at the bar's right. */
  ranges?: ReactNode;
}) {
  const numbers = versions.map((version) => version.number);
  if (picked !== undefined && !numbers.includes(picked)) numbers.unshift(picked);
  return (
    <div
      role="region"
      aria-label="Workflow version"
      className={cn(
        "sticky top-0 z-20 flex min-h-12 flex-wrap items-center gap-x-4 gap-y-2 rounded-md border px-3 py-2",
        picked === undefined ? "bg-paper" : "border-sage bg-sage-soft",
      )}
    >
      <label className="flex items-center gap-2 text-sm">
        <span className="text-muted-foreground">Version</span>
        <Select
          value={picked === undefined ? EVERY : String(picked)}
          onChange={(event) => {
            onPick(event.target.value === EVERY ? undefined : Number(event.target.value));
          }}
        >
          <option value={EVERY}>Every version</option>
          {numbers.map((number) => {
            const current = versions.find((version) => version.number === number)?.current;
            return (
              <option key={number} value={String(number)}>
                v{number}
                {current ? " (current)" : ""}
              </option>
            );
          })}
        </Select>
      </label>
      {picked !== undefined && (
        <>
          <Picked number={picked} version={versions.find((version) => version.number === picked)} />
          <CloseButton
            label="Show every version"
            onClick={() => {
              onPick(undefined);
            }}
          />
        </>
      )}
      {ranges && <div className="ml-auto">{ranges}</div>}
    </div>
  );
}

/** The bar of a page without versions (the project overview): pinned like the version bar, holding the range. */
export function RangeBar({ ranges }: { ranges: ReactNode }) {
  return (
    <div
      role="region"
      aria-label="Time range"
      className="sticky top-0 z-20 flex min-h-12 items-center justify-end rounded-md border bg-paper px-3 py-2"
    >
      {ranges}
    </div>
  );
}
