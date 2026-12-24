import type { QueryClient } from "@tanstack/react-query";

import { groupOf, isStaleBy, type Change } from "@/lib/refresh-groups";
import { WINDOW_MS, type RefreshGroup } from "@/lib/refresh-times";

/**
 * What the hints made stale and is not refetched yet. The first hint for a group starts its window, the ones after it
 * join it, and its end refetches each query they named once, so the last hint is never lost. In a hidden tab nothing
 * refetches: a window that ends there is held until the tab shows, and so is a lost stream's refetch of everything.
 */
export class StaleQueries {
  private readonly windows = new Map<
    RefreshGroup,
    { queries: Set<string>; timer: ReturnType<typeof setTimeout> }
  >();
  private readonly held = new Set<string>();
  private everything = false;

  constructor(private readonly client: QueryClient) {}

  /** Note what the hint makes stale, to refetch at the end of its group's window. */
  hint(change: Change) {
    for (const query of this.client.getQueryCache().getAll()) {
      const group = groupOf(this.client, query);
      if (group && isStaleBy(this.client, query, change)) this.add(group, query.queryHash);
    }
  }

  /** The hints sent meanwhile are lost: everything the page shows is refetched, now or once the tab shows. */
  lost() {
    this.stop();
    this.held.clear();
    this.everything = true;
    if (!hidden()) this.shown();
  }

  /** The tab shows again: refetch what is held, once each. A window still going ends by itself. */
  shown() {
    const all = this.everything;
    const held = new Set(this.held);
    this.everything = false;
    this.held.clear();
    if (all) {
      this.stop();
      void this.client.invalidateQueries();
    } else if (held.size > 0) {
      this.refetch(held);
    }
  }

  /** End every window without refetching. */
  stop() {
    for (const { timer } of this.windows.values()) clearTimeout(timer);
    this.windows.clear();
  }

  private add(group: RefreshGroup, query: string) {
    if (this.held.has(query)) return;
    const going = this.windows.get(group);
    if (going) {
      going.queries.add(query);
      return;
    }
    const queries = new Set([query]);
    const timer = setTimeout(() => {
      this.windows.delete(group);
      if (hidden()) for (const each of queries) this.held.add(each);
      else this.refetch(queries);
    }, WINDOW_MS[group]);
    this.windows.set(group, { queries, timer });
  }

  private refetch(queries: ReadonlySet<string>) {
    void this.client.invalidateQueries({ predicate: (query) => queries.has(query.queryHash) });
  }
}

/** Whether none of the tab can be seen: another one in front, a minimized window, a locked phone. */
export function hidden(): boolean {
  return document.visibilityState === "hidden";
}
