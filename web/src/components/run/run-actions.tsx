import { useState, type ReactNode, type SyntheticEvent } from "react";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useAddInstruction, useStopRun } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import type { QueuedInstruction } from "@/lib/steering";
import { LinkifiedText } from "@/components/linkified-text";
import { InstructionCard } from "@/components/run/instruction-card";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/input";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { Textarea } from "@/components/ui/textarea";
import { overLimit } from "@/lib/limits";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];

// The run's actions (docs/spec/11-ui-and-notifications.md, Pages, refined: Run detail): Stop, which asks why;
// Add instruction, text for the run's agent: the running agent step gets it where its harness can, else the next one;
// each is shown queued until a step takes it (`lib/steering.ts`), then in that step's Instructions tab.

const STOPPING =
  "Stopping: the run ends stopped once its worker has written the handoff note and removed its workspace.";
const TERMINATED =
  "Stopped at once. Its workspace is kept on disk; remove it with `uv run fact cleanup` when done.";

/** A text the action needs, its error, and its submit and cancel buttons. */
export function ActionForm({
  name,
  label,
  help,
  max,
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
  /** The API's longest text (`LIMITS`). */
  max: number;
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
  const blocked = !noText && (!text.trim() || overLimit(text, max));
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!blocked) onSubmit(text.trim());
  };
  return (
    <form aria-label={name} onSubmit={submit} className={cn(CARD, "flex flex-col gap-2 p-3")}>
      {!noText && (
        <Field label={label} help={help} limit={{ value: text, max }}>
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
          disabled={blocked}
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

/** The run's Stop: why, or terminate at once. Its run's page, onboarding and the Needs you card of a gate show it. */
export function StopForm({ runId, onDone }: { runId: string; onDone: (notice?: string) => void }) {
  const stop = useStopRun(runId);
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
      max={LIMITS.StopIn.reason}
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
      max={LIMITS.InstructionIn.text}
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

/**
 * Add instruction's instructions no agent step has taken yet, one card each, stacked oldest first, as wide as the main
 * column. A taken one leaves them for its step's Instructions tab.
 */
export function QueuedInstructions({
  instructions,
}: {
  instructions: readonly QueuedInstruction[];
}) {
  if (instructions.length === 0) return null;
  return (
    <section aria-label="Queued instructions" className="flex flex-col gap-1">
      <Heading level="subsection" as="h2">
        Queued for the next agent step
      </Heading>
      <ul className="flex flex-col gap-2">
        {instructions.map((item) =>
          item.at === undefined ? (
            <li
              key={item.key}
              className="min-w-0 overflow-x-auto rounded-md border border-dashed bg-card px-3 py-2 pb-3 text-sm whitespace-pre"
            >
              <LinkifiedText text={item.text} />
            </li>
          ) : (
            <InstructionCard
              key={item.key}
              author={item.author}
              at={item.at}
              text={item.text}
              queued
            />
          ),
        )}
      </ul>
    </section>
  );
}
