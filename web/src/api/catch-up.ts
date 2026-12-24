import { useEffect } from "react";

import { api } from "@/api/client";

/**
 * Catch a quiet project up from GitHub as someone who may write to it opens it (`quiet`: paused with nothing open, so
 * fact stopped syncing it). The API reads it after answering, at most once every few minutes, and the event stream
 * refreshes the pages with what changed. A failure says nothing: the page shows what fact last read.
 */
export function useCatchUp(project: string, needed: boolean): void {
  useEffect(() => {
    if (!needed) return;
    api
      .POST("/api/v1/projects/{project}/catch-up", { params: { path: { project } } })
      .catch(() => undefined);
  }, [project, needed]);
}
