import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { Tooltip } from "@/components/ui/tooltip";
import { formatExact } from "@/lib/format";
import { formatShare } from "@/lib/insights";
import type { Column } from "@/lib/table";

// The workflow versions that ran in the window (docs/spec/11-ui-and-notifications.md, Workflow dashboard): one row per
// shape of the stage graph, newest first, the current one marked, with when it first ran, its runs in the window and
// the share that succeeded. The dashboard's full table (what changed, times, attempts) is the dashboard's task.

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

const NUMBER = { align: "right", className: "font-mono" } as const;

const COLUMNS: Column<Version>[] = [
  {
    id: "version",
    header: "Version",
    cell: (version) => <VersionCell version={version} />,
    sort: (version) => version.number,
  },
  {
    id: "first_run",
    header: "First run",
    cell: (version) => <FirstRunCell at={version.first_run_at} />,
    sort: (version) => version.first_run_at,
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
    header: "Success rate",
    cell: (version) => formatShare(version.success_rate),
    sort: (version) => version.success_rate,
    ...NUMBER,
  },
];

export function VersionsTable({ versions }: { versions: readonly Version[] }) {
  if (versions.length === 0) {
    return <p className="text-sm text-muted-foreground">No version ran it in this range.</p>;
  }
  return (
    <DataTable
      label="Versions"
      columns={COLUMNS}
      rows={versions}
      rowKey={(version) => String(version.number)}
      minWidth="min-w-[32rem]"
    />
  );
}
