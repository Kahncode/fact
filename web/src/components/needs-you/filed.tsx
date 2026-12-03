import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";

import { usePlanTask } from "@/api/planning-queries";
import { taskQuery, useMarkReady } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { Button } from "@/components/ui/button";

// A task a run nobody watches filed (`task_filed`, such as a `report`'s finding): it waits as `fact:planned` until a
// person triages it. Plan opens its planning view; Mark ready lets the scheduler take it. Either resolves the item.
// A task filed as an idea (`fact:idea`) has no Mark ready: it needs a planning first, and the API refuses it (409). The
// button waits for the task's state (shared with its page's query), and shows if that read fails.

export function FiledCard({
  project,
  taskKey,
  runId,
  showTask = true,
  showRun = true,
}: {
  project: string;
  taskKey: string;
  /** The run that filed it, whose page is the report. */
  runId: string | null | undefined;
  /** Open the task, unless this is its page. */
  showTask?: boolean;
  /** Open the report, unless this is its run's page. */
  showRun?: boolean;
}) {
  const navigate = useNavigate();
  const plan = usePlanTask(project);
  const ready = useMarkReady(project);
  const task = useQuery(taskQuery(project, taskKey));
  const canMarkReady = task.data ? task.data.state !== "idea" : task.isError;
  const onPlan = () => {
    plan.mutate(taskKey, {
      onSuccess: (started) =>
        void navigate({
          to: "/projects/$project/tasks/$key/plan",
          params: { project, key: started.key },
        }),
    });
  };
  const onReady = () => {
    ready.mutate(taskKey);
  };
  return (
    <NeedsYouCard
      reason={
        task.data?.state === "idea"
          ? "A run filed this idea while nobody watched. Plan it to make it a task."
          : "A run filed this task while nobody watched. Plan it, or mark it ready for the scheduler."
      }
      error={(plan.error ?? ready.error)?.message}
    >
      <Button writes size="sm" pending={plan.isPending} onClick={onPlan}>
        <Icon name="ai" />
        Plan
      </Button>
      {canMarkReady && (
        <Button writes size="sm" variant="secondary" pending={ready.isPending} onClick={onReady}>
          <Icon name="ready" />
          Mark ready
        </Button>
      )}
      {showTask && (
        <Button size="sm" variant="secondary" asChild>
          <Link to="/projects/$project/tasks/$key" params={{ project, key: taskKey }}>
            <Icon name="tasks" />
            Open the task
          </Link>
        </Button>
      )}
      {showRun && runId && (
        <Button size="sm" variant="secondary" asChild>
          <Link to="/projects/$project/runs/$runId" params={{ project, runId }}>
            <Icon name="runs" />
            Open the report
          </Link>
        </Button>
      )}
    </NeedsYouCard>
  );
}
