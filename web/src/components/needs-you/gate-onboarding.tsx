import { Link } from "@tanstack/react-router";
import { useId, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { NoteField, type GateControls } from "@/components/needs-you/gate-fields";
import { StopButton } from "@/components/needs-you/gate-stop";
import { useGateStop } from "@/components/needs-you/use-gate-stop";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { noteTooLong } from "@/lib/gate-note";

// Onboarding's two gates (docs/spec/onboarding.md, Onboarding a project), told apart by the `card` their details
// record, never by their stage or summary. `review`: Open PR (or Activate project, the name the workflow gave approving
// when nothing changed) approves; Request changes rejects with the note it needs, which sends the run back to `write`;
// Stop is the run page's Stop. `connect`: Connect a runner opens the project's onboarding view; Connect later approves.

/** The review gate: Open PR or Activate project, Request changes, and Stop. */
export function ReviewGateCard({
  question,
  approveLabel,
  runId,
  controls,
  chat,
}: {
  question: string;
  /** What approving does, as the workflow named it; Open PR without. */
  approveLabel: string | null | undefined;
  runId: string | undefined;
  controls: GateControls;
  /** Chat, the card's last action. */
  chat?: ReactNode;
}) {
  const { note, onDecide, answering, error, shortcuts = false } = controls;
  const form = useId();
  const stop = useGateStop(runId, controls);
  const busy = answering !== undefined;
  const tooLong = noteTooLong(note);
  const unwritten = !note.trim();
  const activates = approveLabel === "Activate project";
  const body = (
    <>
      <form
        id={form}
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy && !tooLong) onDecide("approve");
        }}
      >
        <NoteField
          label="What should change?"
          placeholder="Needed for Request changes"
          controls={controls}
        />
      </form>
      {stop.panel}
    </>
  );
  return (
    <NeedsYouCard reason={question} body={body} error={error}>
      <Button
        writes
        type="submit"
        form={form}
        size="sm"
        disabled={busy || tooLong}
        pending={answering === "approve"}
      >
        <Icon name={activates ? "start" : "pr"} />
        {approveLabel ?? "Open PR"} {shortcuts && <Kbd>a</Kbd>}
      </Button>
      <Button
        writes
        type="button"
        size="sm"
        variant="secondary"
        disabled={busy || tooLong || unwritten}
        pending={answering === "reject"}
        onClick={() => {
          onDecide("reject");
        }}
      >
        <Icon name="edit" />
        Request changes
      </Button>
      {runId && <StopButton stop={stop} busy={busy} shortcuts={shortcuts} />}
      {chat}
    </NeedsYouCard>
  );
}

/** The connect gate: Connect a runner, a link to the project's onboarding view, and Connect later. */
export function ConnectGateCard({
  question,
  subject,
  controls,
  chat,
}: {
  question: string;
  /** The project being onboarded. */
  subject: string | null | undefined;
  controls: GateControls;
  /** Chat, the card's last action. */
  chat?: ReactNode;
}) {
  const { onDecide, answering, error, shortcuts = false } = controls;
  return (
    <NeedsYouCard reason={question} error={error}>
      {subject && (
        <Button size="sm" asChild>
          <Link to="/projects/$project/onboarding" params={{ project: subject }}>
            <Icon name="add" />
            Connect a runner {shortcuts && <Kbd>a</Kbd>}
          </Link>
        </Button>
      )}
      <Button
        writes
        type="button"
        size="sm"
        variant="secondary"
        disabled={answering !== undefined}
        pending={answering === "approve"}
        onClick={() => {
          onDecide("approve");
        }}
      >
        <Icon name="time" />
        Connect later
      </Button>
      {chat}
    </NeedsYouCard>
  );
}
