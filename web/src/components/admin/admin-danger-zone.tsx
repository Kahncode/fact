import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useId, useState } from "react";

import type { Schemas } from "@/api/client";
import { haltQuery, useHalt, useReleaseHalt, useStopAllRuns } from "@/api/halt-queries";
import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { ActionForm } from "@/components/run/run-actions";
import { DANGER_OUTLINE, ROW } from "@/components/settings/danger-row";
import { DangerSection } from "@/components/settings/danger-section";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { apiDate, formatDateTime, formatExact } from "@/lib/format";

// Admin's Danger zone (docs/spec/ui-settings.md, Admin; docs/spec/operations.md, Kill switch), framed as a project's:
// a row that halts or releases the factory (who halted it, since when, why) and one that stops every open run. Each
// button opens a form under its row asking why, as Stop does. Nothing is deleted, so nothing asks to confirm.

type Halt = Schemas["HaltOut"];
type Form = "halt" | "release" | "stop";

const MAX = LIMITS.KillSwitchIn.reason;

/** Since when, by whom and why the factory is halted, and what that stops. */
function HaltFacts({ halt }: { halt: Halt }) {
  const since = apiDate(halt.halted_at);
  return (
    <>
      since{" "}
      <time dateTime={since.toISOString()} title={formatExact(since)}>
        {formatDateTime(since)}
      </time>{" "}
      by {halt.set_by}: &ldquo;{halt.reason}&rdquo; Nothing new starts; runs already going carry on.
    </>
  );
}

/** The halted banner's line. */
export function HaltLine({ halt }: { halt: Halt }) {
  return (
    <>
      <span className="font-semibold">The factory is halted</span> <HaltFacts halt={halt} />
    </>
  );
}

/** Release's form: why the factory may start work again. The Danger zone and the halted banner show it. */
export function ReleaseForm({ onDone }: { onDone: () => void }) {
  const release = useReleaseHalt();
  return (
    <ActionForm
      name="Release the factory"
      label="Why release it"
      help="Every pool fills again at once."
      max={MAX}
      submitLabel="Release"
      submitIcon="start"
      pending={release.isPending}
      error={release.error}
      onSubmit={(reason) => {
        release.mutate(reason, { onSuccess: onDone });
      }}
      onCancel={onDone}
    />
  );
}

function HaltForm({ onDone }: { onDone: () => void }) {
  const halt = useHalt();
  return (
    <ActionForm
      name="Halt the factory"
      label="Why halt it"
      help="No run starts and no slot is granted until it is released. Runs already going carry on."
      max={MAX}
      submitLabel="Halt"
      submitIcon="held"
      destructive
      pending={halt.isPending}
      error={halt.error}
      onSubmit={(reason) => {
        halt.mutate(reason, { onSuccess: onDone });
      }}
      onCancel={onDone}
    />
  );
}

function StopAllForm({ onDone }: { onDone: (notice?: string) => void }) {
  const stop = useStopAllRuns();
  return (
    <ActionForm
      name="Stop all open runs"
      label="Reason"
      help="Each run's next run reads it in its handoff note."
      max={MAX}
      submitLabel="Stop all open runs"
      submitIcon="stop"
      destructive
      pending={stop.isPending}
      error={stop.error}
      onSubmit={(reason) => {
        stop.mutate(reason, {
          onSuccess: ({ stopped = [], failed = [] }) => {
            const refused =
              failed.length > 0 ? ` ${String(failed.length)} could not be asked.` : "";
            onDone(
              `Asked ${String(stopped.length)} runs to stop: each ends stopped once its handoff note is written.${refused}`,
            );
          },
        });
      }}
      onCancel={() => {
        onDone();
      }}
    />
  );
}

/** A row: what it does, its button at the right, and under them what the button opened. */
function Row({
  title,
  help,
  action,
  children,
}: {
  title: string;
  help: ReactNode;
  action: ReactNode;
  children?: ReactNode;
}) {
  const id = useId();
  return (
    <div
      role="group"
      aria-labelledby={id}
      className="flex flex-col gap-3 not-first:border-t not-first:border-status-failed/30 not-first:pt-4"
    >
      <div className={ROW}>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span id={id} className="font-medium">
            {title}
          </span>
          <span className="text-sm text-muted-foreground">{help}</span>
        </div>
        {action}
      </div>
      {children}
    </div>
  );
}

function HaltRow() {
  const query = useQuery(haltQuery);
  const [open, setOpen] = useState(false);
  const close = () => {
    setOpen(false);
  };
  const halt = query.data;
  return (
    <Row
      title={halt ? "The factory is halted" : "Halt the factory"}
      help={
        halt ? (
          <>
            Halted <HaltFacts halt={halt} />
          </>
        ) : (
          "Nothing new starts in any project, even when a person starts it. Runs already going carry on."
        )
      }
      action={
        halt !== undefined &&
        !open && (
          <Button
            variant="secondary"
            onClick={() => {
              setOpen(true);
            }}
            className={DANGER_OUTLINE}
          >
            <Icon name={halt ? "start" : "held"} />
            {halt ? "Release factory" : "Halt factory"}
          </Button>
        )
      }
    >
      {query.isPending && <Loading label="Checking whether the factory is halted…" />}
      {query.isError && (
        <ErrorState
          message="Could not check whether the factory is halted."
          onRetry={() => void query.refetch()}
        />
      )}
      {open && (halt ? <ReleaseForm onDone={close} /> : <HaltForm onDone={close} />)}
    </Row>
  );
}

function StopAllRow() {
  const [open, setOpen] = useState(false);
  const [notice, setNotice] = useState<string>();
  return (
    <Row
      title="Stop all open runs"
      help="Each run pushes its work, writes its handoff note with your reason and holds its task. Halt the factory first, or new runs start in their place."
      action={
        !open && (
          <Button
            variant="secondary"
            onClick={() => {
              setNotice(undefined);
              setOpen(true);
            }}
            className={DANGER_OUTLINE}
          >
            <Icon name="stop" />
            Stop all open runs
          </Button>
        )
      }
    >
      {open && (
        <StopAllForm
          onDone={(done) => {
            setNotice(done);
            setOpen(false);
          }}
        />
      )}
      {notice && (
        <Callout tone="success" role="status">
          {notice}
        </Callout>
      )}
    </Row>
  );
}

export function AdminDangerZone() {
  return (
    <DangerSection>
      <HaltRow />
      <StopAllRow />
    </DangerSection>
  );
}
