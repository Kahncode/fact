import type { Schemas } from "@/api/client";
import { DetailRow } from "@/components/run/detail-row";
import { formatDuration } from "@/lib/format";

// An interactive turn's phase timings, in its step's details (docs/spec/11-ui-and-notifications.md, Run graph): how
// the agent started and how long each phase took from the person's message, as the turn's agent step records them in
// `outputs.timings` (`fact.core.turn_timings`). Only the phases that applied; nothing for any other step.

type Step = Schemas["StepOut"];

const STARTS: Record<string, string> = {
  warm: "Warm",
  cold_start: "Cold start",
  cold_resume: "Cold resume",
};

// each phase in the order a turn runs them, by its field
const PHASES: [field: string, term: string][] = [
  ["slot_wait_ms", "Slot wait"],
  ["workspace_ms", "Workspace"],
  ["container_start_ms", "Container start"],
  ["restore_ms", "Session restore"],
  ["agent_start_ms", "Agent start"],
  ["first_token_ms", "Request to first token"],
  ["model_ms", "Model"],
  ["checkpoint_ms", "Checkpoint"],
  ["total_ms", "Total"],
];

/** A duration in milliseconds: tenths of a second under a minute, else as other durations are shown. */
function formatMs(ms: number): string {
  return ms < 60_000 ? `${(ms / 1000).toFixed(1)}s` : formatDuration(ms / 1000);
}

function timings(step: Step): Record<string, unknown> | null {
  const value = step.outputs?.timings;
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

export function StepTimings({ step }: { step: Step }) {
  const recorded = timings(step);
  if (!recorded) return null;
  const start = typeof recorded.start_type === "string" ? recorded.start_type : null;
  return (
    <dl aria-label="Turn timings" className="text-sm">
      {start && <DetailRow term="Start">{STARTS[start] ?? start}</DetailRow>}
      {PHASES.map(([field, term]) => {
        const ms = recorded[field];
        if (typeof ms !== "number") return null;
        return (
          <DetailRow key={field} term={term}>
            <span className="font-mono">{formatMs(ms)}</span>
          </DetailRow>
        );
      })}
    </dl>
  );
}
