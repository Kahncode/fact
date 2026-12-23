import { useQuery } from "@tanstack/react-query";
import { Navigate } from "@tanstack/react-router";
import { useRef } from "react";

import { trackerQuery, useTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Page } from "@/components/page";
import { PAGE_CLASSES } from "@/lib/page";
import { useRowKeys } from "@/lib/row-keys";
import { scopeOf, TaskTextScopeContext } from "@/lib/task-text-scope";
import { cn } from "@/lib/utils";
import { LiveQuery, Loading } from "@/components/states";
import { useNarrowFrame } from "@/lib/narrow";
import { useRemember } from "@/lib/recent";
import { isSessionTaskKey, isInternalKey } from "@/lib/task-key";
import { TaskDetail } from "@/components/tasks/task-detail";
import { FinishedView } from "@/components/tasks/finished-tasks";
import { AllTasks } from "@/components/tasks/tasks-all";
import { TasksQueue } from "@/components/tasks/tasks-list";
import { ScheduledTasks } from "@/components/tasks/tasks-scheduled";
import { NewTask } from "@/components/tasks/new-task";
import { SideNav } from "@/components/ui/side-nav";
import { FACTORY_PROJECT } from "@/lib/factory";
import type { IconName } from "@/lib/icons";
import type { TasksSearch } from "@/lib/tasks-search";
import { ReadingTasksContext, useReadingTasks } from "@/lib/reading-tasks";

type View = NonNullable<TasksSearch["view"]> | "queue";

const VIEWS: readonly { id: View; label: string; icon: IconName }[] = [
  { id: "queue", label: "Queue", icon: "queue" },
  { id: "scheduled", label: "Scheduled", icon: "scheduled" },
  { id: "all", label: "All tasks", icon: "tasks" },
  { id: "finished", label: "Finished", icon: "finished" },
];

/** The sidebar the tab picks its view in, each view a link to its URL: switching drops every filter, since the queue
 * has none and each other view keeps only its own. */
function Views({ project, view }: { project: string; view: View }) {
  return (
    <SideNav
      label="Tasks"
      groups={[
        {
          items: VIEWS.map((each) => ({
            label: each.label,
            icon: each.icon,
            current: each.id === view,
            link: {
              to: "/projects/$project/tasks",
              params: { project },
              search: each.id === "queue" ? {} : { view: each.id },
            },
          })),
        },
      ]}
    />
  );
}

/** The project's task list in its tracker, at the right of the page's title (as a task page has its own). */
function OpenInTracker({ project }: { project: string }) {
  const tracker = useQuery(trackerQuery(project, {}));
  const url = tracker.data?.tasks_url;
  if (!url) return null;
  return (
    <Button variant="secondary" asChild>
      <a href={url} target="_blank" rel="noreferrer">
        Open task tracker
        <Icon name="external" />
      </a>
    </Button>
  );
}

/**
 * A project's Tasks tab at `/<project>/tasks`: the Queue (the default), its scheduled tasks (`?view=scheduled`), All
 * tasks (`?view=all`), whose search and filters live in the URL too, or Finished (`?view=finished`), with its own,
 * picked in the left sidebar.
 */
export function TasksPage({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}) {
  const view = search.view ?? "queue";
  const reading = useReadingTasks(project);
  // A view can hold several tables (the queue's held groups, say): one set of `j`/`k` keys moves through every row of the view.
  const rows = useRef<HTMLDivElement>(null);
  useRowKeys("Tasks", rows);
  return (
    <Page
      title="Tasks"
      sidebar={<Views project={project} view={view} />}
      actions={
        <div className="flex flex-wrap gap-2">
          {/* the factory project plans nothing */}
          {project !== FACTORY_PROJECT && <NewTask project={project} />}
          <OpenInTracker project={project} />
        </div>
      }
    >
      <div ref={rows} className="flex flex-col gap-6">
        {/* a new project's first sync: each view shows this in place of its empty state, or above what is read */}
        {reading && <Loading label="Reading tasks from GitHub…" />}
        <ReadingTasksContext value={reading}>
          {view === "all" && (
            <AllTasks project={project} search={search} onSearchChange={onSearchChange} />
          )}
          {view === "finished" && (
            <FinishedView project={project} search={search} onSearchChange={onSearchChange} />
          )}
          {view === "scheduled" && <ScheduledTasks project={project} />}
          {view === "queue" && <TasksQueue project={project} />}
        </ReadingTasksContext>
      </div>
    </Page>
  );
}

/** One task's page at `/<project>/tasks/<key>`; its header is the task's own (`TaskDetail`). A session task's is its planning view. */
export function TaskPage({ project, taskKey }: { project: string; taskKey: string }) {
  if (isSessionTaskKey(taskKey)) {
    return (
      <Navigate to="/projects/$project/chats/$key" params={{ project, key: taskKey }} replace />
    );
  }
  return <TaskPageOf project={project} taskKey={taskKey} />;
}

function TaskPageOf({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  const known = task.data;
  const internal = isInternalKey(taskKey); // read from fact alone: no tracker to refresh from
  useRemember(known && { itemType: "task", project, key: known.key, title: known.title });
  useNarrowFrame({ back: { label: "Tasks", to: "/projects/$project/tasks", params: { project } } });
  return (
    // One task: its main column and sidebar together, centered, never stretched apart on a wide window.
    <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES.wide)}>
      <LiveQuery
        query={task}
        source={internal ? "fact" : "the task tracker"}
        quiet
        size="page"
        loading="Loading the task…"
        failed={`Could not load ${taskKey}.`}
      >
        {(data, { placeholder, note }) => (
          <TaskTextScopeContext value={scopeOf(project, data.key)}>
            <TaskDetail
              project={project}
              task={data}
              placeholder={placeholder}
              note={internal ? null : note}
            />
          </TaskTextScopeContext>
        )}
      </LiveQuery>
    </main>
  );
}
