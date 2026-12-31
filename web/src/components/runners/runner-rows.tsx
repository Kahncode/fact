import { Link } from "@tanstack/react-router";
import { useId, useState } from "react";

import type { Schemas } from "@/api/client";
import { useRevokePoolToken } from "@/api/pool-queries";
import { CodeSpans } from "@/components/code-spans";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { Field, Fields } from "@/components/settings/fields";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { StatusChip } from "@/components/ui/chip";
import { Tooltip } from "@/components/ui/tooltip";
import { sentence } from "@/lib/format";
import { FOCUSED_ROW } from "@/lib/row-keys";
import { followRowLink } from "@/lib/row-link";
import { harnessSignIns, runnerState, runTypeLabel, type Pool, type Runner } from "@/lib/runners";
import { cn } from "@/lib/utils";

// A pool card's runners (docs/spec/ui-settings.md, Runners): one row per runner, which is one connection and its token
// (its machine id, its free slots, a harness that cannot sign in, the runs it holds, its state, over what stops it, and Remove), then one per
// token made and never joined, "Waiting to connect", with Cancel. A runner's chevron opens the rest: how it runs the
// pool, its version, how its harnesses sign in. The row of one not connected opens what connects it (`onOpen`), from
// anywhere in it but its own button. While the project is quiet its runners are all Idle, and their rows lead nowhere.

type Token = Schemas["PoolTokenOut"];

/** One row: a runner, or a token waiting to connect. */
type Row =
  | { id: string; runner: Runner; token?: undefined }
  | { id: string; runner?: undefined; token: Token };

const REMOVES = "Remove: its token stops working, and the runner drops the pool within seconds.";

/** What a row of a runner not connected opens, given its token; undefined while a panel is open. */
export type OpenRunner = ((row: Row) => void) | undefined;

function opens(row: Row, onOpen: OpenRunner, quiet: boolean): boolean {
  return onOpen !== undefined && !(row.runner && (row.runner.connected || quiet));
}

/** The muted line under a runner's machine id: its slots, or when a disconnected one was last seen. */
function RunnerFacts({ runner, quiet }: { runner: Runner; quiet: boolean }) {
  const live = quiet || runner.connected;
  return (
    <p className="text-xs text-muted-foreground">
      {live ? (
        <>
          {runner.free} of {runner.slots} slots free
          {runner.shared && " · shared with other projects"}
        </>
      ) : runner.last_seen ? (
        <>
          Last seen <RelativeTime value={runner.last_seen} />
        </>
      ) : (
        "Never seen"
      )}
    </p>
  );
}

function HeldRuns({ project, runner }: { project: string; runner: Runner }) {
  const runs = runner.runs ?? [];
  if (runs.length === 0) return null;
  return (
    <ul aria-label="Runs" className="flex flex-col gap-0.5 text-xs">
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

/** What a runner's chevron opens: the machine's own settings, and the command that changes them there. */
function RunnerDetails({ id, runner }: { id: string; runner: Runner }) {
  const signIns = harnessSignIns(runner);
  return (
    <div id={id} className="flex w-full flex-col gap-3 border-l-2 pl-4 text-sm">
      <Fields>
        <Field term="Name">{runner.name ?? "—"}</Field>
        <Field term="Runs as">{runTypeLabel(runner.type) ?? "—"}</Field>
        <Field term="Harnesses">
          {signIns.length > 0 ? signIns.map(({ label }) => label).join(", ") : "—"}
        </Field>
        <Field term="fact version">{runner.version ?? "—"}</Field>
        <Field term="Last seen">
          {runner.last_seen ? <RelativeTime value={runner.last_seen} /> : "—"}
        </Field>
      </Fields>
      <p className="text-xs text-muted-foreground">
        <code>fact runner configure</code>, on the machine, changes the slots and the sign-ins.
      </p>
    </div>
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
      <Tooltip content={row.token ? "Cancel" : REMOVES}>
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
      <ActionError error={revoke.error} what="do it" />
    </div>
  );
}

function RunnerRow({
  project,
  pool,
  row,
  quiet,
  onOpen,
}: {
  project: string;
  pool: string;
  row: Row;
  quiet: boolean;
  onOpen: OpenRunner;
}) {
  const [detailed, setDetailed] = useState(false);
  const details = useId();
  const { runner, token } = row;
  const name = token ? token.name : runner.machine_id;
  const leads = opens(row, onOpen, quiet);
  const state: ReturnType<typeof runnerState> = runner
    ? runnerState(runner, quiet)
    : { status: "queued", label: "Waiting to connect" };
  return (
    <li
      aria-label={name}
      onClick={leads ? followRowLink : undefined}
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5 first:pt-0 last:pb-0",
        leads && ["cursor-pointer", FOCUSED_ROW],
      )}
    >
      <div className="flex min-w-40 flex-1 flex-col items-start gap-0.5">
        {leads ? (
          <Button
            variant="link"
            className={cn("h-auto p-0", runner && "font-mono")}
            data-row-link=""
            onClick={() => {
              onOpen?.(row);
            }}
          >
            {name}
          </Button>
        ) : (
          <span className={runner ? "font-mono" : "text-muted-foreground"}>{name}</span>
        )}
        {runner && <RunnerFacts runner={runner} quiet={quiet} />}
        {runner && <HeldRuns project={project} runner={runner} />}
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {runner &&
          harnessSignIns(runner)
            .filter(({ missing }) => missing)
            .map(({ label }) => (
              <StatusChip key={label} size="sm" status="waiting">
                {label}
              </StatusChip>
            ))}
        <StatusChip size="sm" status={state.status}>
          {state.label}
        </StatusChip>
      </div>
      <div className="flex items-center">
        <RowAction project={project} pool={pool} row={row} />
        {runner && (
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={`Details of ${name}`}
            aria-expanded={detailed}
            aria-controls={details}
            onClick={() => {
              setDetailed(!detailed);
            }}
          >
            <Icon name="more" className={cn("transition-transform", detailed && "rotate-90")} />
          </Button>
        )}
      </div>
      {state.why && (
        <Callout tone={state.status === "failed" ? "error" : "attention"} className="w-full">
          <CodeSpans text={sentence(state.why)} />
        </Callout>
      )}
      {runner && detailed && <RunnerDetails id={details} runner={runner} />}
    </li>
  );
}

export function RunnerRows({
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
    <ul aria-label={`Runners of ${pool.name}`} className="flex flex-col divide-y">
      {rows.map((row) => (
        <RunnerRow
          key={row.id}
          project={project}
          pool={pool.name}
          row={row}
          quiet={quiet}
          onOpen={onOpen}
        />
      ))}
    </ul>
  );
}
