import { infiniteQueryOptions, queryOptions, type InfiniteData } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { answered } from "@/api/refusal";
import type { paths } from "@/api/schema";

// The Inbox's rows (docs/spec/ui-inbox.md, The list), one per task: the API groups, filters, searches, orders, counts
// and pages them (`fact.api.inbox_rows`). A project's are read under it, which a public view's visitor may; without one,
// every project's. The keys start with `notifications`, so a notification's hint on the stream refetches them.

export type InboxRow = Schemas["InboxRow"];
type InboxPage = Schemas["InboxPage"];
type InboxQuery = NonNullable<paths["/api/v1/inbox"]["get"]["parameters"]["query"]>;
/** What the list takes: its search, its filter, its order, and whether it has the resolved rows. */
export type InboxListed = Omit<InboxQuery, "limit" | "offset" | "item" | "asks">;

/** How many rows a page holds. */
export const INBOX_PAGE = 30;

function readPage(project: string | undefined, query: InboxQuery) {
  return answered(
    project
      ? api.GET("/api/v1/projects/{project}/inbox", { params: { path: { project }, query } })
      : api.GET("/api/v1/inbox", { params: { query } }),
    "could not load the inbox",
  );
}

/** The rows `listed` leaves, a page at a time; the rows shown stay while a changed list's are read. */
export function inboxPagesQuery(project: string | undefined, listed: InboxListed) {
  return infiniteQueryOptions({
    queryKey: ["notifications", "rows", project ?? null, listed],
    queryFn: ({ pageParam }) =>
      readPage(project, { ...listed, limit: INBOX_PAGE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const next = pages.length * INBOX_PAGE;
      return next < last.total ? next : undefined;
    },
    placeholderData: (before: InfiniteData<InboxPage, number> | undefined) => before,
  });
}

/**
 * Home's: the first `limit` rows that ask something of a person, by priority, and how many there are (`total`). A
 * task's hint refetches them too (`isStaleBy`).
 */
export function needsYouQuery(project: string | undefined, limit: number) {
  return queryOptions({
    queryKey: ["notifications", "asks", project ?? null, limit],
    queryFn: () => readPage(project, { asks: true, limit }),
  });
}

/** Whether the list has the notification's row, on whatever page: a search aside, which never closes an item. */
export function inboxHoldsQuery(
  project: string | undefined,
  item: number,
  { filter, resolved }: InboxListed,
) {
  return queryOptions({
    queryKey: ["notifications", "holds", project ?? null, item, { filter, resolved }],
    queryFn: async () => {
      const list = { ...(filter && { filter }), ...(resolved && { resolved }) };
      return (await readPage(project, { ...list, item, limit: 1 })).total > 0;
    },
  });
}

/** The rows loaded, each once: one that moves while you scroll shifts the pages, repeating a row on the next. */
export function loadedRows(data: InfiniteData<InboxPage> | undefined): InboxRow[] {
  const found = new Map<string, InboxRow>();
  for (const row of data?.pages.flatMap((page) => page.rows) ?? []) {
    if (!found.has(row.key)) found.set(row.key, row);
  }
  return [...found.values()];
}

/** The place of the row that holds the notification, -1 when none does. */
export function placeOf(rows: readonly InboxRow[], id: number | undefined): number {
  return id === undefined ? -1 : rows.findIndex((row) => row.item_ids.includes(id));
}
