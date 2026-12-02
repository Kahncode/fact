import type { Schemas } from "@/api/client";
import { RunNeedsYou } from "@/components/needs-you/run-needs";
import { StepOutput } from "@/components/output/step-output";
import { Heading } from "@/components/ui/heading";
import { FACTORY_PROJECT } from "@/lib/factory";
import type { WizardStage } from "@/lib/onboarding";
import { NODE_STATUS_LABELS } from "@/lib/run-graph";

// The current stage in the onboarding view's main pane: a gate waiting on the person is answered here, with the same
// Needs you card as everywhere; any other stage shows its step's output, live while it runs.

type Run = Schemas["RunDetail"];

export function CurrentStage({ run, stage }: { run: Run; stage: WizardStage | undefined }) {
  if (!stage) {
    return (
      <p className="text-sm text-muted-foreground">
        {run.status === "queued"
          ? "The onboarding run is queued: its stages show once it starts."
          : "The run has no stage to show."}
      </p>
    );
  }
  const { step } = stage;
  const gate = stage.executor === "gate" && step?.status === "waiting" && run.needs;
  return (
    <section aria-label="Current stage" className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <Heading level="section">{stage.label}</Heading>
        <span className="text-sm text-muted-foreground">{NODE_STATUS_LABELS[stage.status]}</span>
      </div>
      {gate && <RunNeedsYou run={run} project={FACTORY_PROJECT} />}
      {!gate && step && (
        <div className="flex h-[32rem] min-h-0 flex-col">
          <StepOutput step={step} />
        </div>
      )}
      {!step && <p className="text-sm text-muted-foreground">Not started yet.</p>}
    </section>
  );
}
