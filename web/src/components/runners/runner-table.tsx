import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { useRevokePoolToken } from "@/api/pool-queries";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { StatusChip } from "@/components/ui/chip";
import { Tooltip } from "@/components/ui/tooltip";
import { followRowLink } from "@/lib/row-link";
import { FOCUSED_ROW } from "@/lib/row-keys";
import type { Column } from "@/lib/table";
import { harnessSignIns, runnerState, runTypeLabel, type Pool, type Runner } from "@/lib/runners";
import { cn } from "@/lib/utils";

// A pool card's runners (docs/spec/ui-settings.md, Runners): one row per runner, which is one connection and its token
// (its machine id over its name, fact version and last seen, how it runs the pool, slots, the runs it holds, how its
// harnesses sign in, its state and Remove), then one per token made and never joined, "Waiting to connect", with Cancel.
// The row of one not connected opens what connects it (`onOpen`), from anywhere in it but its own button. Remove and
// Cancel are quiet icons, so the row fits the card and the card's Pause is its one red action. While the project
// is quiet its runners are all Idle, and their rows open nothing.

type Token = Schemas["PoolTokenOut"];

/** One row: a runner, or a token waiting to connect. */
type Row =
  | { id: string; runner: Runner; token?: undefined }
  | { id: string; runner?: undefined; token: Token };

const MUTED = <span className="text-muted-foreground">—</span>;

/** What a row of a runner not connected opens, given its token; undefined while a panel is open. */
export type OpenRunner = ((row: Row) => void) | undefined;

function opens(row: Row, onOpen: OpenRunner, quiet: boolean): boolean {
  return onOpen !== undefined && !(row.runner && (row.runner.connected || quiet));
}

/** The muted line under a runner's machine id: `Runner 1 · 0.28.3 · seen 5 minutes ago`, without what is not known. */
function RunnerAbout({ runner }: { runner: Runner }) {
  const known = [runner.name, runner.version].filter(Boolean).join(" · ");
  if (!known && !runner.last_seen) return null;
  return (
    <span className="text-xs text-muted-foreground">
      {known}
      {runner.last_seen && (
        <>
          {known && " · "}seen <RelativeTime value={runner.last_seen} />
        </>
      )}
    </span>
  );
}

function RunnerName({ row, onOpen, quiet }: { row: Row; onOpen: OpenRunner; quiet: boolean }) {
  const name = row.token ? row.token.name : row.runner.machine_id;
  const shown = opens(row, onOpen, quiet) ? (
    <Button
      variant="link"
      className={cn("h-auto p-0", row.runner && "font-mono")}
      data-row-link=""
      onClick={() => {
        onOpen?.(row);
      }}
    >
      {name}
    </Button>
  ) : (
    <span className={row.runner ? "font-mono whitespace-nowrap" : "text-muted-foreground"}>
      {name}
    </span>
  );
  if (row.token) return shown;
  return (
    <div className="flex flex-col items-start">
      {shown}
      <RunnerAbout runner={row.runner} />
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

function SignIns({ runner }: { runner: Runner }) {
  const signIns = harnessSignIns(runner);
  if (signIns.length === 0) return MUTED;
  return (
    <ul className="flex flex-col items-start gap-0.5 text-xs whitespace-nowrap">
      {signIns.map(({ label, missing }) => (
        <li key={label}>
          {missing ? (
            <StatusChip size="sm" status="waiting">
              {label}
            </StatusChip>
          ) : (
            label
          )}
        </li>
      ))}
    </ul>
  );
}

function RowAction({ project, pool, row }: { project: string; pool: string; row: Row }) {
  const revoke = useRevokePoolToken(project, pool);
  const tokenId = row.token ? row.token.id : row.runner.token_id;
  if (tokenId === null) return null; // a runner on the factory's own credential has no token to revoke
  const action = row.token ? "Cancel" : "Remove";
  const name = row.token ? row.token.name : row.runner.machine_id;
  return (
    <div className="flex flex-col items-end gap-1">
      <Tooltip content={action}>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`${action} ${name}`}
          writes
          pending={revoke.isPending}
          onClick={() => {
            revoke.mutate(tokenId);
          }}
        >
          {/* the spinner takes the icon's place: the button has room for one */}
          {!revoke.isPending && <Icon name={row.token ? "close" : "delete"} />}
        </Button>
      </Tooltip>
      {revoke.isError && <ErrorState message={`Could not do it: ${revoke.error.message}`} />}
    </div>
  );
}

function columns(project: string, pool: string, quiet: boolean, onOpen: OpenRunner): Column<Row>[] {
  return [
    {
      id: "runner",
      header: "Runner",
      cell: (row) => <RunnerName row={row} onOpen={onOpen} quiet={quiet} />,
    },
    {
      id: "type",
      header: "Runs as",
      hint: "How the machine runs the pool, from its heartbeat: Docker runs each task in a container, Local on the machine itself.",
      cell: (row) => (row.runner && runTypeLabel(row.runner.type)) ?? MUTED,
    },
    {
      id: "slots",
      header: "Slots",
      hint: "How many tasks the machine takes at once, shared by every project it serves. On the machine, `fact runner configure --slots <n>` changes it.",
      cell: (row) => {
        if (!row.runner) return MUTED;
        const slots = String(row.runner.slots);
        return (
          <>
            {quiet || row.runner.connected ? `${slots} · ${String(row.runner.free)} free` : slots}
            {row.runner.shared && (
              <div className="text-xs text-muted-foreground">shared with other projects</div>
            )}
          </>
        );
      },
    },
    {
      id: "runs",
      header: "Runs",
      cell: (row) => (row.runner ? <HeldRuns project={project} runner={row.runner} /> : MUTED),
    },
    {
      id: "harnesses",
      header: "Harnesses",
      hint: "How each harness the machine runs signs in: with a subscription, an API key, or missing. On the machine, `fact runner configure` changes it.",
      cell: (row) => (row.runner ? <SignIns runner={row.runner} /> : MUTED),
    },
    {
      id: "state",
      header: "State",
      cell: (row) => {
        const state = row.runner
          ? runnerState(row.runner, quiet)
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

export function RunnerTable({
  project,
  pool,
  quiet = false,
  onOpen,
}: {
  project: string;
  pool: Pool;
  quiet?: boolean;
  onOpen: OpenRunner;
}) {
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
      columns={columns(project, pool.name, quiet, onOpen)}
      rows={rows}
      rowKey={(row) => row.id}
      rowProps={(row) =>
        opens(row, onOpen, quiet)
          ? { onClick: followRowLink, className: cn("cursor-pointer", FOCUSED_ROW) }
          : {}
      }
      minWidth="min-w-[48rem]"
    />
  );
}
