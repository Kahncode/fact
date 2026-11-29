import { useQuery } from "@tanstack/react-query";

import { taskQuery } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { TaskLink } from "@/components/links";
import { Markdown } from "@/components/markdown";
import { TaskRuns } from "@/components/tasks/task-runs";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { useNow } from "@/lib/use-now";

// The task an inbox item is about, under its call to action (docs/spec/11-ui-and-notifications.md, Inbox): what a
// person needs to decide or answer. The task page's own parts: its description whole, its runs, its sidebar.

export function TaskContext({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useQuery(taskQuery(project, taskKey));
  const now = useNow();
  if (task.isPending) {
    return <p className="text-sm text-muted-foreground">Loading the task…</p>;
  }
  if (task.isError) {
    return (
      <p className="text-sm text-muted-foreground">
        Could not load the task. <TaskLink project={project} taskKey={taskKey} />
      </p>
    );
  }
  const detail = task.data;
  return (
    <section aria-label="Task" className="@container flex min-w-0 flex-col gap-4 border-t pt-4">
      <div className="flex min-w-0 flex-col gap-1">
        <h3 className="text-xl font-semibold wrap-anywhere">{detail.title || detail.key}</h3>
        <TaskLink project={project} taskKey={detail.key} url={detail.url} />
      </div>
      <div className="grid gap-6 @3xl:grid-cols-[minmax(0,1fr)_14rem]">
        <div className="flex min-w-0 flex-col gap-4">
          {detail.body.trim() ? (
            <Markdown
              text={detail.body}
              reading={false}
              className="rounded-md border bg-paper p-4"
            />
          ) : (
            <p className="text-sm text-muted-foreground">No description.</p>
          )}
          <div className="flex flex-col gap-2">
            <h4 className="flex items-center gap-2 font-sans text-sm font-semibold">
              <Icon name="runs" className="text-ink-muted" />
              Runs
            </h4>
            <TaskRuns project={project} runs={detail.runs} now={now} />
          </div>
        </div>
        <TaskSidebar project={project} task={detail} />
      </div>
    </section>
  );
}
