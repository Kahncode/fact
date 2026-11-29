import type { Task } from "@/api/task-queries";
import { TaskActions } from "@/components/tasks/task-actions";
import {
  TaskKeyLink,
  TaskRunLink,
  TaskStateBadge,
  TrackerLink,
} from "@/components/tasks/task-bits";

// One row of the Tasks page: key, title, state, type, complexity, priority, last run, the tracker, the actions.

export function TaskRow({ project, task }: { project: string; task: Task }) {
  return (
    <tr data-task={task.key} className="border-t align-top">
      <td className="px-3 py-2 whitespace-nowrap">
        <TaskKeyLink project={project} taskKey={task.key} row />
      </td>
      <td className="max-w-96 px-3 py-2 text-sm">{task.title}</td>
      <td className="px-3 py-2">
        <TaskStateBadge state={task.state} />
        {task.state === "blocked" && (
          <p className="text-xs text-muted-foreground">waits on {task.blocked_by.join(", ")}</p>
        )}
      </td>
      <td className="px-3 py-2 text-sm">{task.type}</td>
      <td className="px-3 py-2 text-sm">{task.complexity}</td>
      <td className="px-3 py-2 text-sm">{task.priority}</td>
      <td className="px-3 py-2">
        {task.last_run ? (
          <TaskRunLink project={project} run={task.last_run} />
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className="px-3 py-2 whitespace-nowrap">
        {task.url ? (
          <TrackerLink url={task.url} label="Tracker" />
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className="px-3 py-2">
        <TaskActions project={project} task={task} />
      </td>
    </tr>
  );
}
