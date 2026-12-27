import type { Schemas } from "@/api/client";
import { waitsOnNeed } from "@/components/needs-you/need";
import { RunNeedsYou } from "@/components/needs-you/run-needs";
import { LinkifiedText } from "@/components/linkified-text";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// A gate step in the side panel: while it waits on what the run needs, the run's Needs you card, as everywhere else;
// otherwise what it asked and how it was answered. The gate step's outputs carry its id, details and decision
// (`record_gate_opened`, `record_gate_answered`).

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

// As stored: only the keys given, and a project's own gate may give one another shape.
type StoredDetails = {
  [
    Key in keyof Schemas["GateDetails"] as string extends Key
      ? never
      : number extends Key
        ? never
        : Key
  ]?: unknown;
};

function details(step: Step): StoredDetails {
  const found = step.outputs?.details;
  return found && typeof found === "object" ? found : {};
}

export function GateStep({
  run,
  step,
  project,
}: {
  run: Run;
  step: Step;
  project: string | undefined;
}) {
  if (waitsOnNeed(run, step)) return <RunNeedsYou run={run} project={project} />;
  const gate = details(step);
  const asked = text(gate.question) || text(gate.summary);
  const decision = text(step.outputs?.decision);
  if (!asked && !decision) return null;
  return (
    <section aria-label="Gate" className="flex flex-col gap-1 text-sm">
      {asked && <p className="reading whitespace-pre-wrap">{asked}</p>}
      {decision && (
        <p>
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
