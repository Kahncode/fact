import { Icon } from "@/components/icons";
import { stepExecutorIcon } from "@/lib/icons";
import type { Place, WizardStage } from "@/lib/onboarding";
import { NODE_DOTS, NODE_STATUS_LABELS } from "@/lib/run-graph";
import { cn } from "@/lib/utils";
import { StatusDot } from "@/components/ui/status-dot";

// The onboarding run's stages down the side of its view: each done, current or to come, with its status; Connect a
// runner, open beside them, is marked "meanwhile".

const PLACES: Record<Place, string> = {
  done: "Done",
  current: "Current",
  to_come: "To come",
  meanwhile: "Meanwhile",
};

export function OnboardingStages({ stages }: { stages: readonly WizardStage[] }) {
  return (
    <nav aria-label="Onboarding stages">
      <ol className="flex flex-col gap-1">
        {stages.map((stage) => (
          <li
            key={stage.stage}
            aria-current={stage.place === "current" ? "step" : undefined}
            aria-label={`${stage.label}: ${PLACES[stage.place]}, ${NODE_STATUS_LABELS[stage.status]}`}
            className={cn(
              "flex items-center gap-2 rounded-md px-3 py-2 text-sm",
              (stage.place === "current" || stage.place === "meanwhile") &&
                "bg-paper-sunken font-semibold",
              stage.place === "to_come" && "text-ink-muted",
            )}
          >
            <StatusDot status={NODE_DOTS[stage.status]} />
            <Icon name={stepExecutorIcon(stage.executor)} />
            <span className="min-w-0 flex-1 truncate">
              {stage.label}
              {stage.place === "meanwhile" && (
                <span className="font-normal text-muted-foreground"> · meanwhile</span>
              )}
            </span>
            {stage.place === "done" && <Icon name="approve" className="text-status-passed" />}
          </li>
        ))}
      </ol>
    </nav>
  );
}
