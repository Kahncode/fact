import { QueryClient, type Query } from "@tanstack/react-query";

import { refreshGroup } from "@/lib/refresh-groups";
import { SAFETY_NET_MS } from "@/lib/refresh-times";

/** Lists and counts, which hints keep fresh, are read again now and then in case one was lost. */
function safetyNet(query: Pick<Query, "queryKey">): number | false {
  const group = refreshGroup(query.queryKey);
  return group === "list" || group === "count" ? SAFETY_NET_MS : false;
}

/**
 * The app's cache (docs/spec/ui.md, How fresh a page is). Coming back to the tab, or to the network, refetches nothing
 * by itself: the change hints say what did change meanwhile (`@/lib/live-updates`), and a lost stream refetches
 * everything once it is back. TanStack Query runs no poll, the safety net's included, in a hidden tab.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
        refetchInterval: safetyNet,
      },
    },
  });
}
