import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";

import type { Schemas } from "@/api/client";
import { haltQuery, useHalt, useReleaseHalt, useStopAllRuns } from "@/api/halt-queries";
import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { ActionForm } from "@/components/run/run-actions";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Section } from "@/components/ui/heading";
import { apiDate, formatDateTime, formatExact } from "@/lib/format";

// Admin's Kill switch (docs/spec/11-ui-and-notifications.md, Admin; 19-cloud.md, Kill switch): whether the factory is
// halted (who, since when, why) with Halt or Release, each asking a reason in a form under the header as Stop does, and
// Stop all open runs with a reason. Nothing is deleted, so nothing asks to confirm.

type Halt = Schemas["HaltOut"];
type Form = "halt" | "release" | "stop";

const MAX = LIMITS.KillSwitchIn.reason;

/** Since when, by whom and why the factory is halted. */
export function HaltLine({ halt }: { halt: Halt }) {
  const since = apiDate(halt.halted_at);
  return (
    <>
      <span className="font-semibold">The factory is halted</span> since{" "}
      <time dateTime={since.toISOString()} title={formatExact(since)}>
        {formatDateTime(since)}
      </time>{" "}
      by {halt.set_by}: &ldquo;{halt.reason}&rdquo; Nothing new starts; runs already going carry on.
    </>
  );
}

/** Release's form: why the factory may start work again. The Kill switch page and the halted banner show it. */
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

function HaltState({ halt }: { halt: Halt | null }) {
  if (!halt) {
    return (
      <Callout tone="neutral" icon="start" role="status">
        <span className="font-semibold">Running.</span> The factory starts work as usual.
      </Callout>
    );
  }
  return (
    <Callout tone="error" icon="held" role="status">
      <HaltLine halt={halt} />
    </Callout>
  );
}

export function AdminKillSwitch() {
  const haltId = useId();
  const stopId = useId();
  const halt = useQuery(haltQuery);
  const [form, setForm] = useState<Form | null>(null);
  const [notice, setNotice] = useState<string>();
  const close = () => {
    setForm(null);
  };
  const halted = halt.data !== undefined && halt.data !== null;
  const toggle =
    halt.data === undefined || form === "halt" || form === "release" ? null : halted ? (
      <Button
        size="sm"
        onClick={() => {
          setForm("release");
        }}
      >
        <Icon name="start" />
        Release
      </Button>
    ) : (
      <Button
        variant="destructive"
        size="sm"
        onClick={() => {
          setForm("halt");
        }}
      >
        <Icon name="held" />
        Halt
      </Button>
    );
  return (
    <div className="flex flex-col gap-8">
      <Section id={haltId} title="Kill switch" actions={toggle}>
        <p className="text-sm text-muted-foreground">
          Halt stops anything new from starting, everywhere: no run starts and no slot is granted, a
          person&apos;s start included. Runs already going carry on.
        </p>
        {halt.isPending && <Loading label="Loading the kill switch…" />}
        {halt.isError && (
          <ErrorState
            message="Could not load the kill switch."
            onRetry={() => void halt.refetch()}
          />
        )}
        {halt.data !== undefined && <HaltState halt={halt.data} />}
        {form === "halt" && <HaltForm onDone={close} />}
        {form === "release" && <ReleaseForm onDone={close} />}
      </Section>
      <Section
        id={stopId}
        title="Stop all open runs"
        actions={
          form !== "stop" && (
            <Button
              variant="destructive"
              size="sm"
              onClick={() => {
                setNotice(undefined);
                setForm("stop");
              }}
            >
              <Icon name="stop" />
              Stop all open runs
            </Button>
          )
        }
      >
        <p className="text-sm text-muted-foreground">
          Each open run stops as Stop does one: it pushes its work, writes its handoff note with
          your reason and holds its task. Halt first, or new runs start in their place.
        </p>
        {form === "stop" && (
          <StopAllForm
            onDone={(done) => {
              setNotice(done);
              close();
            }}
          />
        )}
        {notice && (
          <Callout tone="success" role="status">
            {notice}
          </Callout>
        )}
      </Section>
    </div>
  );
}
