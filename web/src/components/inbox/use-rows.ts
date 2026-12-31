import { useInfiniteQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { inboxPagesQuery, loadedRows, type InboxRow } from "@/api/inbox-queries";
import type { InboxControls } from "@/lib/inbox-search";
import { useSettled } from "@/lib/use-settled";

/** Whether the row is addressed to the factory, not a project: shown only in Home's inbox, under Factory. */
export function isFactory(row: InboxRow): boolean {
  return row.item.project_id == null;
}

/**
 * The rows the controls leave, as many pages as were loaded, with what the API counts. The search is asked once its
 * typing pauses (`asked`), at once when it is cleared.
 */
export function useRows(project: string | undefined, controls: InboxControls) {
  const typed = controls.q?.trim() ?? "";
  const settled = useSettled(typed);
  const asked = typed && settled;
  const { filter, sort, resolved } = controls;
  const pages = useInfiniteQuery(
    inboxPagesQuery(project, {
      ...(asked && { q: asked }),
      ...(filter && { filter }),
      ...(sort && { sort }),
      ...(resolved && { resolved }),
    }),
  );
  const rows = useMemo(() => loadedRows(pages.data), [pages.data]);
  const last = pages.data?.pages.at(-1);
  return {
    pages,
    rows,
    asked,
    counts: last?.counts,
    total: last?.total,
    /** The rows are the controls' own, not those of before while theirs are read. */
    loaded: last !== undefined && !pages.isPlaceholderData,
  };
}

export type Rows = ReturnType<typeof useRows>;
