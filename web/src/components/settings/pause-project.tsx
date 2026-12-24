import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { DANGER_OUTLINE, ROW } from "@/components/settings/danger-row";
import { usePause } from "@/components/settings/use-pause";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";

export function PauseRow({ project }: { project: Schemas["ProjectOut"] }) {
  const toggle = usePause(project.name);
  const paused = project.paused;
  return (
    <div className="flex flex-col gap-2">
      <div className={ROW}>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="font-medium">
            {paused ? "This project is paused" : "Pause this project"}
          </span>
          <span className="text-sm text-muted-foreground">
            fact starts nothing by itself in a paused project. Runs already going finish, and you
            can still start work. With nothing open, fact stops syncing the project until someone
            opens it.
          </span>
        </div>
        <Button
          variant="secondary"
          pending={toggle.isPending}
          onClick={() => {
            toggle.mutate(!paused);
          }}
          className={DANGER_OUTLINE}
        >
          <Icon name={paused ? "start" : "held"} />
          {paused ? "Resume project" : "Pause project"}
        </Button>
      </div>
      {toggle.isError && (
        <ErrorState message={`Could not pause or resume the project: ${toggle.error.message}`} />
      )}
    </div>
  );
}
