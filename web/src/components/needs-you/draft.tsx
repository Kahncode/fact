import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DiscardButton } from "@/components/plan/session-actions";
import { usePlan } from "@/components/tasks/use-plan";
import { Button } from "@/components/ui/button";

// A planning session left idle (`draft_saved`, docs/spec/11-ui-and-notifications.md, What notifies): its run stopped
// after `interactive.idle_stop` without a message and its draft waits. Resume planning starts a new run from it (the
// planner's own session restored); Discard draft deletes it, after a confirmation. Either resolves the item, and so
// does a commit.

export function DraftCard({
  project,
  taskKey,
  showTask = true,
}: {
  project: string;
  taskKey: string;
  /** Open the planning view, unless this is the task's page. */
  showTask?: boolean;
}) {
  const { plan, start } = usePlan(project);
  return (
    <NeedsYouCard
      reason="This planning session was left idle, so its run stopped and its draft is saved. Resume planning picks it up where it stopped."
      error={plan.error?.message}
    >
      <Button
        writes
        size="sm"
        pending={plan.isPending}
        onClick={() => {
          start(taskKey);
        }}
      >
        <Icon name="ai" />
        Resume planning
      </Button>
      <DiscardButton project={project} taskKey={taskKey} label="Discard draft" size="sm" />
      {showTask && (
        <Button size="sm" variant="secondary" asChild>
          <Link to="/projects/$project/tasks/$key/plan" params={{ project, key: taskKey }}>
            Open the planning view
          </Link>
        </Button>
      )}
    </NeedsYouCard>
  );
}
