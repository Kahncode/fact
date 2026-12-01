import { useState, type ReactNode, type SyntheticEvent } from "react";

import type { Schemas } from "@/api/client";
import { useAddInstruction, useStopRun } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import { LinkifiedText } from "@/components/linkified-text";
import { Button } from "@/components/ui/button";
import { usePageActions } from "@/lib/page-actions";

type Run = Schemas["RunDetail"];

// The run's actions (docs/spec/11-ui-and-notifications.md, Pages, refined: Run detail): Stop, which asks why;
// Add instruction, text for the run's next agent step, shown queued until a step takes it.

const STOPPING =
  "Stopping: the run ends stopped once its worker has written the handoff note and removed its workspace.";
const TERMINATED =
  "Stopped at once. Its workspace is kept on disk; remove it with `uv run fact cleanup` when done.";

/** A text the action needs, its error, and its submit and cancel buttons. */
function ActionForm({
  name,
  prompt,
  submitLabel,
  destructive = false,
  pending,
  error,
  onSubmit,
  onCancel,
  children,
}: {
  name: string;
  prompt: string;
  submitLabel: string;
  destructive?: boolean;
  pending: boolean;
  error: Error | null;
  onSubmit: (text: string) => void;
  onCancel: () => void;
  children?: ReactNode;
}) {
  const [text, setText] = useState("");
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    onSubmit(text.trim());
  };
  return (
    <form
      aria-label={name}
      onSubmit={submit}
      className="flex flex-col gap-2 rounded-md border bg-card p-3"
    >
      <label className="flex flex-col gap-1 text-sm">
        {prompt}
        <textarea
          required
          autoFocus
          value={text}
          onChange={(event) => {
            setText(event.target.value);
          }}
          rows={3}
          className="w-full rounded-md border bg-card px-3 py-2 text-sm"
        />
      </label>
      {children}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
      <div className="flex gap-2">
        <Button
          type="submit"
          variant={destructive ? "destructive" : "default"}
          size="sm"
          disabled={!text.trim()}
          pending={pending}
        >
          {submitLabel}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => {
            onCancel();
          }}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}

export function StopForm({ run, onDone }: { run: Run; onDone: (notice?: string) => void }) {
  const stop = useStopRun(run.id);
  const [force, setForce] = useState(false);
  const submit = (reason: string) => {
    stop.mutate(
      { reason, force },
      {
        onSuccess: () => {
          onDone(force ? TERMINATED : STOPPING);
        },
      },
    );
  };
  return (
    <ActionForm
      name="Stop the run"
      prompt="Why stop it? The next run of the task gets this in its handoff note."
      submitLabel="Stop run"
      destructive
      pending={stop.isPending}
      error={stop.error}
      onSubmit={submit}
      onCancel={() => {
        onDone();
      }}
    >
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={force}
          onChange={(event) => {
            setForce(event.target.checked);
          }}
        />
        Terminate at once (when no worker serves its version): no handoff note, the workspace is
        kept
      </label>
    </ActionForm>
  );
}

function InstructionForm({ run, onDone }: { run: Run; onDone: () => void }) {
  const add = useAddInstruction(run.id);
  return (
    <ActionForm
      name="Add an instruction"
      prompt="Instruction for the run's next agent step (a running step is not interrupted)"
      submitLabel="Queue instruction"
      pending={add.isPending}
      error={add.error}
      onSubmit={(text) => {
        add.mutate(text, {
          onSuccess: () => {
            onDone();
          },
        });
      }}
      onCancel={() => {
        onDone();
      }}
    />
  );
}

/** What is queued for the next agent step; it leaves once a step takes it. */
export function QueuedInstructions({ instructions }: { instructions: readonly string[] }) {
  if (instructions.length === 0) return null;
  return (
    <section aria-label="Queued instructions" className="flex flex-col gap-1 text-sm">
      <h2 className="text-base font-semibold">Queued for the next agent step</h2>
      <ul className="flex flex-col gap-1">
        {instructions.map((text, index) => (
          <li
            key={index}
            className="reading rounded-md border border-dashed bg-card px-3 py-2 whitespace-pre-wrap"
          >
            <LinkifiedText text={text} />
          </li>
        ))}
      </ul>
    </section>
  );
}

export function RunActions({ run }: { run: Run }) {
  const [open, setOpen] = useState<"stop" | "instruction" | null>(null);
  const [notice, setNotice] = useState<string>();
  const active = run.status !== "finished";
  const close = (message?: string) => {
    setOpen(null);
    setNotice(message);
  };
  const stop = () => {
    setOpen("stop");
  };
  const addInstruction = () => {
    setOpen("instruction");
  };
  // The header's command box offers Add instruction, never Stop (`page-actions.ts`).
  usePageActions(
    active
      ? [
          {
            id: "run:add-instruction",
            label: "Add instruction",
            detail: run.id,
            run: addInstruction,
          },
        ]
      : [],
  );
  return (
    <div className="flex flex-col gap-3">
      {active && (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={stop}>
            <Icon name="stop" />
            Stop
          </Button>
          <Button variant="outline" size="sm" onClick={addInstruction}>
            <Icon name="instruct" />
            Add instruction
          </Button>
        </div>
      )}
      {open === "stop" && <StopForm run={run} onDone={close} />}
      {open === "instruction" && <InstructionForm run={run} onDone={close} />}
      {notice && (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      )}
    </div>
  );
}
