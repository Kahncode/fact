import type { ReactNode } from "react";

import { TaskLink } from "@/components/links";
import { splitTaskKeys } from "@/lib/task-key";
import { useTaskTextScope } from "@/lib/task-text-scope";

/**
 * Text with every task key it names shown as a task link (fact's page and the tracker's), as the Task column shows
 * one. The project and task repository default to the page's (`TaskTextScopeContext`). `mark` renders the plain text
 * between the links (a search's matches marked).
 */
export function LinkifiedText({
  text,
  project,
  repo,
  mark,
}: {
  text: string;
  project?: string | undefined;
  repo?: string | undefined;
  mark?: ((text: string) => ReactNode) | undefined;
}) {
  const scope = useTaskTextScope();
  const parts = splitTaskKeys(text, repo ?? scope.repo);
  return (
    <>
      {parts.map((part, index) =>
        typeof part === "string" ? (
          mark ? (
            // the parts never reorder: their position is their identity
            <span key={index}>{mark(part)}</span>
          ) : (
            part
          )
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
