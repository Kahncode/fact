import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { Tooltip } from "@/components/ui/tooltip";
import { formatShare } from "@/lib/insights";
import type { Column } from "@/lib/table";

// The versions that ran a workflow (docs/spec/11-ui-and-notifications.md, Insights): one row per build its runs
// recorded (`<factory SHA[:12]>+<config version>`), named by its fact version, with the factory commit, the project
// config version (the home's `.fact/` tree hash) and the home commit. Hashes are shortened; the tooltip has them whole.

type Version = Schemas["BuildInsight"];

const SHORT = 7;

/** A hash shortened to its first characters, whole in its tooltip. */
function Hash({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-muted-foreground">—</span>;
  return (
    <Tooltip content={<code className="break-all">{value}</code>}>
      <code tabIndex={0} className="rounded-sm">
        {value.slice(0, SHORT)}
      </code>
    </Tooltip>
  );
}

/** The factory commit: the build id's part before `+`. */
function factoryCommit(build: string | null): string | null {
  return build?.split("+")[0] ?? null;
}

function VersionCell({ version }: { version: Version }) {
  if (!version.worker_version) return <span className="text-muted-foreground">Not recorded</span>;
  return (
    <Tooltip content={<code className="break-all">{version.worker_version}</code>}>
      <span tabIndex={0} className="inline-flex items-baseline gap-2 rounded-sm">
        <span className="font-mono font-bold">{version.fact_version ?? "Unknown"}</span>
        <code className="text-xs text-muted-foreground">
          {factoryCommit(version.worker_version)?.slice(0, SHORT)}
        </code>
      </span>
    </Tooltip>
  );
}

const NUMBER = { align: "right", className: "font-mono" } as const;

const COLUMNS: Column<Version>[] = [
  {
    id: "version",
    header: "Version",
    cell: (version) => <VersionCell version={version} />,
    sort: (version) => version.fact_version ?? version.worker_version,
  },
  {
    id: "config",
    header: "Project config",
    cell: (version) => <Hash value={version.config_version} />,
  },
  {
    id: "home",
    header: "Home commit",
    cell: (version) => <Hash value={version.home_sha} />,
  },
  {
    id: "runs",
    header: "Runs",
    cell: (version) => version.runs,
    sort: (version) => version.runs,
    ...NUMBER,
  },
  {
    id: "finished",
    header: "Finished",
    cell: (version) => version.finished,
    sort: (version) => version.finished,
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
      rowKey={(version) => version.worker_version ?? ""}
      minWidth="min-w-[40rem]"
    />
  );
}
