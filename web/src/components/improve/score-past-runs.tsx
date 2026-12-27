import { useScorePastRuns } from "@/api/scorer-queries";
import { ChoiceButton } from "@/components/improve/improve-actions";
import { ActionError } from "@/components/ui/action-error";
import { now } from "@/lib/clock";

// Score past runs (docs/spec/experiments.md, What asks for scores), in a scorer's row and on its page: it asks the scorer
// to score the runs that ended in a recent range, and says how many wait for it.

const DAY_MS = 86_400_000;
const RANGES = [
  { id: "7", label: "The last 7 days" },
  { id: "30", label: "The last 30 days" },
  { id: "90", label: "The last 90 days" },
];

export function ScorePastRuns({
  project,
  scorer,
  size = "default",
  variant = "secondary",
}: {
  project: string;
  scorer: string;
  size?: "default" | "sm";
  variant?: "default" | "secondary";
}) {
  const score = useScorePastRuns(project);
  return (
    <div className="flex flex-col items-end gap-1 max-lg:items-start">
      <ChoiceButton
        label="Score past runs"
        icon="scorer"
        menu="Score the runs that ended in"
        size={size}
        variant={variant}
        choices={RANGES}
        pending={score.isPending}
        onPick={(days) => {
          const end = now();
          score.mutate({ scorer, start: new Date(end.getTime() - Number(days) * DAY_MS), end });
        }}
      />
      {score.data && (
        <span role="status" className="text-xs text-muted-foreground">
          {score.data.waiting} runs wait for it
        </span>
      )}
      <ActionError error={score.error} what="score past runs" />
    </div>
  );
}
