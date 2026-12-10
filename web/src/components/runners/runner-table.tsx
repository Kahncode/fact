import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { useRevokePoolToken } from "@/api/pool-queries";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { StatusChip } from "@/components/ui/chip";
import type { Column } from "@/lib/table";
import { runnerState, runTypeLabel, type Pool, type Runner } from "@/lib/runners";

// A pool card's runners (docs/spec/11-ui-and-notifications.md, Runners): one row per runner, which is one connection
// and its token (its name, machine id, how it runs the pool, slots, the runs it holds, last seen, fact version, its
// state and Remove), then one per token made and never joined, "Waiting to connect", with Cancel.

type Token = Schemas["PoolTokenOut"];

/** One row: a runner, or a token waiting to connect. */
type Row =
  | { id: string; runner: Runner; token?: undefined }
  | { id: string; runner?: undefined; token: Token };

const MUTED = <span className="text-muted-foreground">—</span>;

function RunnerName({ row }: { row: Row }) {
  if (row.token) return <span className="text-muted-foreground">{row.token.name}</span>;
  return (
    <div className="flex flex-col">
      <span className="font-mono">{row.runner.machine_id}</span>
      {row.runner.name && <span className="text-xs text-muted-foreground">{row.runner.name}</span>}
    </div>
  );
}

function HeldRuns({ project, runner }: { project: string; runner: Runner }) {
  const runs = runner.runs ?? [];
  if (runs.length === 0) return MUTED;
  return (
    <ul className="flex flex-col gap-0.5 text-xs">
      {runs.map((run) => (
        <li key={run.id}>
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId: run.id }}
            className="font-mono text-sage-ink hover:underline"
          >
            {run.id.slice(0, 8)}
          </Link>{" "}
          {run.title ?? run.task_key}
        </li>
      ))}
    </ul>
  );
}

function RowAction({ project, pool, row }: { project: string; pool: string; row: Row }) {
  const revoke = useRevokePoolToken(project, pool);
  const tokenId = row.token ? row.token.id : row.runner.token_id;
  if (tokenId === null) return null; // a runner on the factory's own credential has no token to revoke
  return (
    <div className="flex flex-col items-end gap-1">
      <Button
        variant={row.token ? "secondary" : "destructive"}
        size="sm"
        writes
        pending={revoke.isPending}
        onClick={() => {
          revoke.mutate(tokenId);
        }}
      >
        <Icon name={row.token ? "close" : "delete"} />
        {row.token ? "Cancel" : "Remove"}
      </Button>
      {revoke.isError && <ErrorState message={`Could not do it: ${revoke.error.message}`} />}
    </div>
  );
}

function columns(project: string, pool: string): Column<Row>[] {
  return [
    { id: "runner", header: "Runner", cell: (row) => <RunnerName row={row} /> },
    {
      id: "type",
      header: "Runs as",
      hint: "How the machine runs the pool, from its heartbeat: Docker runs each task in a container, Local on the machine itself.",
      cell: (row) => (row.runner && runTypeLabel(row.runner.type)) ?? MUTED,
    },
    {
      id: "slots",
      header: "Slots",
      cell: (row) => {
        if (!row.runner) return MUTED;
        const slots = String(row.runner.slots);
        return row.runner.connected ? `${slots} · ${String(row.runner.free)} free` : slots;
      },
    },
    {
      id: "runs",
      header: "Runs",
      cell: (row) => (row.runner ? <HeldRuns project={project} runner={row.runner} /> : MUTED),
    },
    {
      id: "seen",
      header: "Last seen",
      cell: (row) =>
        row.runner?.last_seen ? <RelativeTime value={row.runner.last_seen} /> : MUTED,
    },
    {
      id: "version",
      header: "Version",
      cell: (row) =>
        row.runner?.version ? <span className="font-mono">{row.runner.version}</span> : MUTED,
    },
    {
      id: "state",
      header: "State",
      cell: (row) => {
        const state = row.runner
          ? runnerState(row.runner)
          : { status: "queued" as const, label: "Waiting to connect" };
        return (
          <StatusChip size="sm" status={state.status}>
            {state.label}
          </StatusChip>
        );
      },
    },
    {
      id: "action",
      header: "",
      align: "right",
      cell: (row) => <RowAction project={project} pool={pool} row={row} />,
    },
  ];
}

export function RunnerTable({ project, pool }: { project: string; pool: Pool }) {
  const rows: Row[] = [
    ...(pool.connections ?? []).map((runner) => ({
      id: `runner-${runner.machine_id}-${String(runner.token_id)}`,
      runner,
    })),
    ...(pool.waiting ?? []).map((token) => ({ id: `token-${String(token.id)}`, token })),
  ];
  return (
    <DataTable
      label={`Runners of ${pool.name}`}
      columns={columns(project, pool.name)}
      rows={rows}
      rowKey={(row) => row.id}
      minWidth="min-w-[48rem]"
    />
  );
}
