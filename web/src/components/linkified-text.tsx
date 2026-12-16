import type { ReactNode } from "react";

import { TaskLink } from "@/components/links";
import { useTaskTextScope } from "@/lib/task-text-scope";
import { splitLinks } from "@/lib/text-links";

/**
 * Plain text with its links clickable: every web address opens in a new tab, and every task key it names is a task link
 * (fact's page and the tracker's), as the Task column shows one. The project and task repository default to the page's
 * (`TaskTextScopeContext`). `mark` renders the plain text and the addresses (a search's matches marked).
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
  const parts = splitLinks(text, repo ?? scope.repo);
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
        ) : "url" in part ? (
          <a
            key={index} // the parts never reorder: their position is their identity
            href={part.url}
            target="_blank"
            rel="noreferrer"
            className="wrap-anywhere text-sage-ink underline"
          >
            {mark ? mark(part.url) : part.url}
          </a>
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
