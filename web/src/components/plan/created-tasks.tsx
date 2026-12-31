import { TaskLink } from "@/components/links";
import type { Applied, Proposal } from "@/lib/proposal";

/** The tasks the commit created, each linked with its title, under its step. */
export function CreatedTasks({
  project,
  proposal,
  written,
}: {
  project: string;
  proposal: Proposal | undefined;
  written: Applied | undefined;
}) {
  const created = (proposal?.create ?? []).flatMap((task) => {
    const key = written?.created[task.ref];
    return key ? [{ key, title: task.title }] : [];
  });
  if (created.length === 0) return null;
  return (
    <ul aria-label="Tasks created" className="flex flex-col gap-0.5">
      {created.map((task) => (
        <li key={task.key} className="flex items-baseline gap-2">
          <TaskLink project={project} taskKey={task.key} short />
          <span>{task.title}</span>
        </li>
      ))}
    </ul>
  );
}
