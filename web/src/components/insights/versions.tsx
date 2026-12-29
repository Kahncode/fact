import type { KeyboardEvent } from "react";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { Empty } from "@/components/states";
import { Tooltip } from "@/components/ui/tooltip";
import { formatDuration, formatExact } from "@/lib/format";
import { formatDecimal, formatShare } from "@/lib/insights";
import type { Column } from "@/lib/table";
import { cn } from "@/lib/utils";

// The workflow versions that ran in the window (docs/spec/ui-insights.md, Workflow dashboard): one row per
// shape of the stage graph, newest first, the current one marked, with when it first ran, what changed from the
// version before (stages added and removed, by label), its runs in the window, the share that succeeded, its median
// machine time and attempts per stage. A click on a row (or Enter, Space) picks the version.

type Version = Schemas["VersionInsight"];

const firstRun = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });

function VersionCell({ version }: { version: Version }) {
  return (
    <span className="inline-flex items-baseline gap-2">
      <span className="font-mono font-bold">v{version.number}</span>
      {version.current && <span className="text-xs text-muted-foreground">Current</span>}
    </span>
  );
}

function FirstRunCell({ at }: { at: string }) {
  const date = new Date(at);
  return (
    <Tooltip content={formatExact(date)}>
      <time tabIndex={0} dateTime={at} className="rounded-sm">
        {firstRun.format(date)}
      </time>
    </Tooltip>
  );
}

function ChangesCell({ version }: { version: Version }) {
  if (version.added.length === 0 && version.removed.length === 0) {
    return <span className="text-muted-foreground">{version.number === 1 ? "First" : "—"}</span>;
  }
  return (
    <span className="flex flex-col">
      {version.added.length > 0 && (
        <span>
          <span className="text-muted-foreground">Added </span>
          {version.added.map((stage) => stage.label).join(", ")}
        </span>
      )}
      {version.removed.length > 0 && (
        <span>
          <span className="text-muted-foreground">Removed </span>
          {version.removed.map((stage) => stage.label).join(", ")}
        </span>
      )}
    </span>
  );
}

const NUMBER = { align: "right", className: "font-mono whitespace-nowrap" } as const;

const COLUMNS: Column<Version>[] = [
  {
    id: "version",
    header: "Version",
    cell: (version) => <VersionCell version={version} />,
    sort: (version) => version.number,
  },
  {
    id: "first_run",
    header: "First ran",
    cell: (version) => <FirstRunCell at={version.first_run_at} />,
    sort: (version) => version.first_run_at,
  },
  {
    id: "changes",
    header: "What changed",
    cell: (version) => <ChangesCell version={version} />,
  },
  {
    id: "runs",
    header: "Runs",
    cell: (version) => version.runs,
    sort: (version) => version.runs,
    ...NUMBER,
  },
  {
    id: "success",
    header: "Succeeded",
    cell: (version) => formatShare(version.success_rate),
    sort: (version) => version.success_rate,
    ...NUMBER,
  },
  {
    id: "machine_time",
    header: "Median machine time",
    hint: "Only while a run's steps run, no wait on a person included",
    cell: (version) =>
      version.median_machine_seconds === null
        ? "—"
        : formatDuration(version.median_machine_seconds),
    sort: (version) => version.median_machine_seconds,
    ...NUMBER,
  },
  {
    id: "attempts",
    header: "Attempts per stage",
    hint: "Attempts averaged over each stage a run reached",
    cell: (version) => formatDecimal(version.attempts_per_stage),
    sort: (version) => version.attempts_per_stage,
    ...NUMBER,
  },
];

function pickableRow(version: Version, picked: number | undefined, onPick: (n: number) => void) {
  const selected = version.number === picked;
  return {
    tabIndex: 0,
    "aria-selected": selected,
    className: cn(
      "cursor-pointer focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-sage",
      selected && "bg-sage-soft hover:bg-sage-soft",
    ),
    onClick: () => {
      onPick(version.number);
    },
    onKeyDown: (event: KeyboardEvent) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      onPick(version.number);
    },
  };
}

export function VersionsTable({
  versions,
  picked,
  onPick,
}: {
  versions: readonly Version[];
  picked: number | undefined;
  onPick: (version: number) => void;
}) {
  if (versions.length === 0) {
    return <Empty title="No versions in this range" sketch="boat" size="small" />;
  }
  return (
    <DataTable
      label="Versions"
      columns={COLUMNS}
      rows={versions}
      rowKey={(version) => String(version.number)}
      rowProps={(version: Version) => pickableRow(version, picked, onPick)}
      minWidth="min-w-[56rem]"
    />
  );
}
