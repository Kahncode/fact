import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useAnswerGate } from "@/api/run-actions";
import { LinkifiedText } from "@/components/linkified-text";
import { Button } from "@/components/ui/button";

type Step = Schemas["StepOut"];

// A gate step in the side panel: the question it asks and, while it is open, approve or reject with a note. The
// gate step's outputs carry its id and details (`record_gate_opened`), so the panel needs no live status query.

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function details(step: Step): Record<string, unknown> {
  const found = step.outputs?.details;
  return found && typeof found === "object" ? (found as Record<string, unknown>) : {};
}

function GateForm({ runId, gateId }: { runId: string; gateId: string }) {
  const answer = useAnswerGate(runId);
  const [note, setNote] = useState("");
  const send = (decision: "approve" | "reject") => {
    answer.mutate({ gateId, decision, note: note.trim() });
  };
  return (
    <div className="flex flex-col gap-2">
      <label className="flex flex-col gap-1 text-sm">
        Note (optional, such as why you reject)
        <textarea
          value={note}
          onChange={(event) => {
            setNote(event.target.value);
          }}
          rows={2}
          className="w-full rounded-md border bg-card px-3 py-2 text-sm"
        />
      </label>
      {answer.isError && (
        <p role="alert" className="text-sm text-status-failed">
          Could not answer: {answer.error.message}
        </p>
      )}
      {answer.isSuccess && (
        <p role="status" className="text-sm">
          Answered.
        </p>
      )}
      <div className="flex gap-2">
        <Button
          size="sm"
          disabled={answer.isPending}
          onClick={() => {
            send("approve");
          }}
        >
          Approve
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={answer.isPending}
          onClick={() => {
            send("reject");
          }}
        >
          Reject
        </Button>
      </div>
    </div>
  );
}

export function GateAnswer({ runId, step }: { runId: string; step: Step }) {
  const gate = details(step);
  const question = text(gate.question) || text(gate.summary) || text(step.outputs?.kind);
  const gateId = text(step.outputs?.gate_id);
  const decision = text(step.outputs?.decision);
  return (
    <section aria-label="Gate" className="flex flex-col gap-2">
      <h3 className="text-base font-semibold">Gate</h3>
      {question && (
        <p className="reading text-sm whitespace-pre-wrap">
          <LinkifiedText text={question} />
        </p>
      )}
      {step.status === "waiting" && gateId && <GateForm runId={runId} gateId={gateId} />}
      {decision && (
        <p className="text-sm">
          Answered <strong>{decision}</strong>
          {text(step.outputs?.note) && (
            <>
              : <LinkifiedText text={text(step.outputs?.note)} />
            </>
          )}
        </p>
      )}
    </section>
  );
}
