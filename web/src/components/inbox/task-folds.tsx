import { useTask } from "@/api/task-queries";
import { LiveQuery } from "@/components/states";
import { RunRows } from "@/components/tasks/run-rows";
import { Description } from "@/components/tasks/task-detail";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { FoldedCard } from "@/components/ui/folded-card";

/**
 * The task an inbox item is about, on a narrow window (docs/spec/ui-inbox.md, On a narrow window): its description
 * whole, then its runs and what fact controls of it, each a folded card. Its title and key are the item's own.
 */
export function TaskFolds({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  return (
    <section aria-label="Task" className="flex min-w-0 flex-col gap-3">
      <LiveQuery
        query={task}
        source="the task tracker"
        loading="Loading the task…"
        failed={`Could not load ${taskKey}.`}
      >
        {(detail, { placeholder, note }) => (
          <>
            {note}
            <Description task={detail} placeholder={placeholder} />
            <FoldedCard title="Runs" value={placeholder ? "–" : detail.runs.length}>
              <RunRows project={project} runs={detail.runs} />
            </FoldedCard>
            <FoldedCard
              title="Details"
              value={[detail.effective_priority ?? detail.priority, detail.type]
                .filter(Boolean)
                .join(", ")}
            >
              <TaskSidebar project={project} task={detail} />
            </FoldedCard>
          </>
        )}
      </LiveQuery>
    </section>
  );
}
