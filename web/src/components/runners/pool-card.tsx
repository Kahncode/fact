import { useState } from "react";

import { LIMITS } from "@/api/limits";
import { usePausePool, useResumePool } from "@/api/pool-queries";
import { CodeSpans } from "@/components/home/banners";
import { Icon } from "@/components/icons";
import { OpenPanel, type Panel } from "@/components/runners/open-panel";
import { RunnerTable, type OpenRunner } from "@/components/runners/runner-table";
import { Empty } from "@/components/states";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { StatusChip } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import { Field, Input } from "@/components/ui/input";
import { Surface } from "@/components/ui/surface";
import { overLimit } from "@/lib/limits";
import {
  IDLE,
  capLabel,
  connectedLabel,
  pauseLabel,
  poolLoad,
  poolName,
  type Pool,
} from "@/lib/runners";

// One pool of Settings' Runners section (docs/spec/ui-settings.md, Runners): its name, its priority and cap, its status line
// (runners connected, slots free of total, or Idle while the project is quiet; its pause with who set it), Pause or Resume (no timer: a person's pause
// lasts until a person resumes), Connect a runner, then its runners, or the empty state with the `factory` sketch. The
// row of a token waiting to connect opens Connect a runner with a new token in its place; a Disconnected runner's opens
// how to start it again.

function StatusLine({ pool, idle }: { pool: Pool; idle: boolean }) {
  const load = poolLoad(pool);
  return (
    <>
      {idle ? (
        <StatusChip size="sm" status={IDLE.status}>
          {IDLE.label}
        </StatusChip>
      ) : load.connected > 0 ? (
        <StatusChip size="sm" status="passed">
          {connectedLabel(load.connected)}
        </StatusChip>
      ) : (
        <StatusChip size="sm" status="failed">
          No runner connected
        </StatusChip>
      )}
      {!idle && load.connected > 0 && (
        <StatusChip size="sm" status={load.free > 0 ? "passed" : "queued"}>
          {load.free} of {load.slots} slots free
        </StatusChip>
      )}
      {pool.pause && (
        <StatusChip size="sm" status="waiting">
          {pauseLabel(pool.pause)}
        </StatusChip>
      )}
    </>
  );
}

/** Pause's form: a person's pause says why, and has no end. */
function PauseForm({
  project,
  pool,
  onDone,
}: {
  project: string;
  pool: string;
  onDone: () => void;
}) {
  const pause = usePausePool(project, pool);
  const [reason, setReason] = useState("");
  const max = LIMITS.PauseIn.reason;
  const submit = () => {
    if (reason.trim() && !overLimit(reason, max))
      pause.mutate(reason.trim(), { onSuccess: onDone });
  };
  return (
    <form
      className="flex flex-wrap items-start gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <Field
        label="Why pause it"
        hideLabel
        limit={{ value: reason, max }}
        className="min-w-60 flex-1"
      >
        <Input
          size="sm"
          placeholder="Why pause it"
          value={reason}
          autoFocus
          onChange={(event) => {
            setReason(event.target.value);
          }}
        />
      </Field>
      <Button type="button" variant="secondary" size="sm" onClick={onDone}>
        Cancel
      </Button>
      <Button
        type="submit"
        variant="destructive"
        size="sm"
        writes
        pending={pause.isPending}
        disabled={!reason.trim() || overLimit(reason, max)}
      >
        <Icon name="held" />
        Pause
      </Button>
      <ActionError error={pause.error} what="pause it" />
    </form>
  );
}

function PauseButton({
  project,
  pool,
  onPause,
}: {
  project: string;
  pool: Pool;
  onPause: () => void;
}) {
  const resume = useResumePool(project, pool.name);
  if (!pool.pause) {
    return (
      <Button variant="destructive" size="sm" writes onClick={onPause}>
        <Icon name="held" />
        Pause
      </Button>
    );
  }
  return (
    <Button
      variant="secondary"
      size="sm"
      writes
      pending={resume.isPending}
      onClick={() => {
        resume.mutate();
      }}
    >
      <Icon name="start" />
      Resume
    </Button>
  );
}

function ConnectButton({ onClick }: { onClick: () => void }) {
  return (
    <Button size="sm" writes onClick={onClick}>
      <Icon name="add" />
      Connect a runner
    </Button>
  );
}

export function PoolCard({
  project,
  pool,
  quiet = false,
}: {
  project: string;
  pool: Pool;
  quiet?: boolean;
}) {
  const [panel, setPanel] = useState<Panel>();
  const [pausing, setPausing] = useState(false);
  const name = poolName(pool.name);
  const empty = (pool.connections ?? []).length === 0 && (pool.waiting ?? []).length === 0;
  const idle = quiet && (pool.connections ?? []).length > 0;
  const reconnecting = pool.connections?.find(
    (runner) => runner.token_id !== null && runner.token_id === panel?.reconnect,
  );
  // a runner removed while its panel was open closes it
  const open = panel && (panel.reconnect === undefined || reconnecting) ? panel : undefined;
  const connect = () => {
    setPanel({});
  };
  const openRow: OpenRunner = ({ runner, token }) => {
    if (token) setPanel({ replaces: { id: token.id, name: token.name } });
    else if (runner.token_id !== null) setPanel({ reconnect: runner.token_id });
  };
  return (
    <Surface aria-label={`Pool ${name}`} role="region" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Heading level="subsection" className="font-mono">
          {name}
        </Heading>
        {typeof pool.priority === "number" && (
          <span className="text-sm text-muted-foreground">
            Priority {pool.priority} · {capLabel(pool)}
          </span>
        )}
        <StatusLine pool={pool} idle={idle} />
        <span className="flex-1" />
        {!(pausing && !pool.pause) && (
          <PauseButton
            project={project}
            pool={pool}
            onPause={() => {
              setPausing(true);
            }}
          />
        )}
        {!empty && !open && <ConnectButton onClick={connect} />}
      </div>
      {pausing && !pool.pause && (
        <PauseForm
          project={project}
          pool={pool.name}
          onDone={() => {
            setPausing(false);
          }}
        />
      )}
      {pool.pause && (
        <p className="text-sm text-muted-foreground">
          {pool.pause.set_by === "fact" ? (
            <>
              <CodeSpans text={pool.pause.reason} />{" "}
              {pool.pause.file ? "Fix the workflow" : "Fix it on that machine"}, then resume the
              pool.
            </>
          ) : (
            <>
              Paused: &ldquo;{pool.pause.reason}&rdquo; Runs already going carry on; no new run
              starts.
            </>
          )}
        </p>
      )}
      {idle && (
        <p className="text-sm text-muted-foreground">
          The project is paused with nothing open, so its runners are not serving it. They pick it
          up again when you resume it or start something.
        </p>
      )}
      {open && (
        <OpenPanel
          project={project}
          pool={name}
          panel={open}
          runner={reconnecting}
          onPanel={setPanel}
        />
      )}
      {empty && !open && (
        <Empty title="No runner yet" sketch="factory" size="section">
          <div className="flex flex-col items-center gap-3">
            <span>Nothing runs until a machine joins.</span>
            <ConnectButton onClick={connect} />
          </div>
        </Empty>
      )}
      {!empty && (
        <>
          <RunnerTable
            project={project}
            pool={pool}
            quiet={quiet}
            onOpen={open ? undefined : openRow}
          />
          <p className="text-xs text-muted-foreground">
            The bin removes a runner from this pool: its token stops working, and the runner drops
            the pool within seconds.
          </p>
        </>
      )}
    </Surface>
  );
}
