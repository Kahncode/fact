import {
  QueryClient,
  type InvalidateOptions,
  type InvalidateQueryFilters,
  type Query,
  type QueryKey,
} from "@tanstack/react-query";

import { refreshGroup } from "@/lib/refresh-groups";
import { SAFETY_NET_MS } from "@/lib/refresh-times";

/** Lists and counts, which hints keep fresh, are read again now and then in case one was lost. */
function safetyNet(query: Pick<Query, "queryKey">): number | false {
  const group = refreshGroup(query.queryKey);
  return group === "list" || group === "count" ? SAFETY_NET_MS : false;
}

/** Whether a page's query is being read for the first time, or again after nothing but failures. */
function onFirstRead(query: Query): boolean {
  return query.isActive() && query.state.data === undefined && query.state.fetchStatus !== "idle";
}

/**
 * TanStack Query's client, but nothing invalidated during a query's first read is lost. An invalidation starts a read
 * under way again, except a first one, which it joins: that answer may be from before the change, and its arrival clears
 * the invalidation, so the page would show the old state until something else changed. Here such a query is read once
 * more after its first read ends. The first read is not cancelled: a slow one under steady hints would never end.
 */
class FreshQueryClient extends QueryClient {
  /** The queries to read again once their first read ends, each with the end of that second read. */
  private readonly again = new Map<Query, Promise<void>>();

  override async invalidateQueries<TTaggedQueryKey extends QueryKey = QueryKey>(
    filters?: InvalidateQueryFilters<TTaggedQueryKey>,
    options?: InvalidateOptions,
  ): Promise<void> {
    const reading = this.getQueryCache()
      .findAll(filters as InvalidateQueryFilters)
      .filter(onFirstRead);
    await Promise.all([
      super.invalidateQueries(filters, options),
      ...reading.map((query) => this.readAgain(query)),
    ]);
  }

  private readAgain(query: Query): Promise<void> {
    const waiting = this.again.get(query);
    if (waiting) return waiting;
    const next = async () => {
      this.again.delete(query); // an invalidation from here on is about the second read
      await this.invalidateQueries({ predicate: (each) => each === query });
    };
    const done = query.fetch().then(next, next); // the read under way, joined
    this.again.set(query, done);
    return done;
  }
}

/**
 * The app's cache (docs/spec/ui.md, How fresh a page is). Coming back to the tab, or to the network, refetches nothing
 * by itself: the change hints say what did change meanwhile (`@/lib/live-updates`), and a lost stream refetches
 * everything once it is back. TanStack Query runs no poll, the safety net's included, in a hidden tab.
 */
export function createQueryClient(): QueryClient {
  return new FreshQueryClient({
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
        refetchInterval: safetyNet,
      },
    },
  });
}
