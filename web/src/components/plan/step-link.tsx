import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import type { StepAttempt } from "@/lib/output-stream";
import { useSessionVariant } from "@/lib/session-variant";

/** A turn's step: the attempt, and its id, which opens its panel on the run's page. */
export interface TurnStep extends StepAttempt {
  id: string;
}

/** The turn's step, its panel open on the run's page: its whole transcript. None in a new project's setup, which names no run. */
export function StepLink({ project, step }: { project: string; step: TurnStep }) {
  if (useSessionVariant() === "setup") return null;
  return (
    <Link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: step.run_id }}
      search={{ step: step.id }}
      className="inline-flex items-center gap-1 text-xs text-sage-ink hover:underline"
    >
      <Icon name="runs" />
      Open the step
    </Link>
  );
}
