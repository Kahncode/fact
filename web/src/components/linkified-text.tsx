import { TaskLink } from "@/components/links";
import { localTimes } from "@/lib/format";
import { splitTaskKeys } from "@/lib/task-key";
import { useTaskTextScope } from "@/lib/task-text-scope";

/**
 * Text with every task key it names shown as a task link (fact's page and the tracker's), as the Task column shows
 * one. The project and task repository default to the page's (`TaskTextScopeContext`).
 */
export function LinkifiedText({
  text,
  project,
  repo,
}: {
  text: string;
  project?: string | undefined;
  repo?: string | undefined;
}) {
  const scope = useTaskTextScope();
  const parts = splitTaskKeys(localTimes(text), repo ?? scope.repo);
  return (
    <>
      {parts.map((part, index) =>
        typeof part === "string" ? (
          part
        ) : (
          <TaskLink
            key={index} // the parts never reorder: their position is their identity
            project={project ?? scope.project}
            taskKey={part.key}
            label={part.text}
            inline
          />
        ),
      )}
    </>
  );
}
