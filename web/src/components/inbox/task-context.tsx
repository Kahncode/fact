import { useTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { TaskLink } from "@/components/links";
import { LiveQuery } from "@/components/states";
import { Description } from "@/components/tasks/task-detail";
import { TaskRuns } from "@/components/tasks/task-runs";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { Heading } from "@/components/ui/heading";
import { useNow } from "@/lib/use-now";

// The task an inbox item is about, under what it asks (docs/spec/11-ui-and-notifications.md, Inbox): what a person
// needs to decide or answer, from the task page's own parts: its title, key and tracker link, its description whole,
// its runs and a compact sidebar. Shown at once from fact's copy of the task, then refreshed from its tracker.

export function TaskContext({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  const now = useNow();
  return (
    <section aria-label="Task" className="@container flex min-w-0 flex-col gap-4 border-t pt-6">
      <LiveQuery
        query={task}
        source="the task tracker"
        loading="Loading the task…"
        failed={`Could not load ${taskKey}.`}
      >
        {(detail, { placeholder, note }) => (
          <>
            <div className="flex min-w-0 flex-col gap-1">
              <Heading level="subsection" className="wrap-anywhere">
                {detail.title || detail.key}
              </Heading>
              <TaskLink project={project} taskKey={detail.key} url={detail.url} />
              {note}
            </div>
            <div className="grid gap-6 @3xl:grid-cols-[minmax(0,1fr)_14rem]">
              <div className="flex min-w-0 flex-col gap-4">
                <Description task={detail} placeholder={placeholder} />
                <div className="flex flex-col gap-2">
                  <Heading level="label" as="h4" className="flex items-center gap-2">
                    <Icon name="runs" />
                    Runs
                  </Heading>
                  {placeholder ? (
                    <p className="animate-pulse text-sm text-muted-foreground">Reading its runs…</p>
                  ) : (
                    <TaskRuns project={project} runs={detail.runs} now={now} />
                  )}
                </div>
              </div>
              <TaskSidebar project={project} task={detail} />
            </div>
          </>
        )}
      </LiveQuery>
    </section>
  );
}
