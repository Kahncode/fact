import { useState, type ReactNode, type SyntheticEvent } from "react";

import type { Schemas } from "@/api/client";
import { useAddInstruction, useStopRun } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import type { RunInstruction } from "@/lib/steering";
import { LinkifiedText } from "@/components/linkified-text";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { StatusChip } from "@/components/ui/chip";
import { Field } from "@/components/ui/input";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];

// The run's actions (docs/spec/11-ui-and-notifications.md, Pages, refined: Run detail): Stop, which asks why;
// Add instruction, text for the run's agent: the running agent step gets it where its harness can, else the next one;
// each is shown queued, then delivered and to which step (`lib/steering.ts`).

const STOPPING =
  "Stopping: the run ends stopped once its worker has written the handoff note and removed its workspace.";
const TERMINATED =
  "Stopped at once. Its workspace is kept on disk; remove it with `uv run fact cleanup` when done.";

/** A text the action needs, its error, and its submit and cancel buttons. */
function ActionForm({
  name,
  label,
  help,
  submitLabel,
  submitIcon,
  destructive = false,
  noText = false,
  pending,
  error,
  onSubmit,
  onCancel,
  children,
}: {
  name: string;
  label: string;
  /** What happens with the text, under the field. */
  help?: string;
  submitLabel: string;
  submitIcon: IconName;
  destructive?: boolean;
  /** The action needs no text: no field, and the text sent is empty. */
  noText?: boolean;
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
    <form aria-label={name} onSubmit={submit} className={cn(CARD, "flex flex-col gap-2 p-3")}>
      {!noText && (
        <Field label={label} help={help}>
          <Textarea
            required
            autoFocus
            value={text}
            onChange={(event) => {
              setText(event.target.value);
            }}
            rows={3}
          />
        </Field>
      )}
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
          disabled={!noText && !text.trim()}
          pending={pending}
        >
          <Icon name={submitIcon} />
          {submitLabel}
        </Button>
        <Button
          type="button"
          variant="secondary"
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
      { reason: force ? "" : reason, force },
      {
        onSuccess: () => {
          onDone(force ? TERMINATED : STOPPING);
        },
      },
    );
  };
  return (
    <ActionForm
      name="Stop run"
      label="Reason"
      help="The next run reads it in its handoff note."
      noText={force}
      submitLabel="Stop run"
      submitIcon="stop"
      destructive
      pending={stop.isPending}
      error={stop.error}
      onSubmit={submit}
      onCancel={() => {
        onDone();
      }}
    >
      <Checkbox
        checked={force}
        onChange={(event) => {
          setForce(event.target.checked);
        }}
      >
        Terminate at once, only when no worker runs this run's version. No handoff note is written
        and the workspace stays
      </Checkbox>
    </ActionForm>
  );
}

export function InstructionForm({ run, onDone }: { run: Run; onDone: () => void }) {
  const add = useAddInstruction(run.id);
  return (
    <ActionForm
      name="Add instruction"
      label="Your instruction for the agent"
      help="The agent step running now gets it as soon as it can, without losing its work. With none running, the next step gets it."
      submitLabel="Send instruction"
      submitIcon="instruct"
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

/** Every instruction added to the run: queued until an agent step has it, then delivered, and to which step. */
export function RunInstructions({ instructions }: { instructions: readonly RunInstruction[] }) {
  if (instructions.length === 0) return null;
  return (
    <section aria-label="Instructions" className="flex flex-col gap-1 text-sm">
      <Heading level="subsection" as="h2">
        Instructions
      </Heading>
      <ul className="flex flex-col gap-1">
        {instructions.map((item) => (
          <li
            key={item.key}
            className={cn(
              "flex flex-col gap-1.5 rounded-md border bg-card px-3 py-2",
              !item.delivered && "border-dashed",
            )}
          >
            <div className="flex flex-wrap items-center gap-2">
              <StatusChip status={item.status} size="sm">
                {item.where}
              </StatusChip>
              {item.author && <span className="text-xs text-muted-foreground">{item.author}</span>}
            </div>
            {/* long technical text (paths, logs, stack traces) keeps its lines as written and scrolls sideways,
                never broken mid-token (#760) */}
            <div className="overflow-x-auto whitespace-pre">
              <LinkifiedText text={item.text} />
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
