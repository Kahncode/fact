import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";

// Query keys start with the kind of row they show (`runs`, `steps`, `notifications`, `projects`, `tasks`,
// `insights`), so a change hint from `/api/v1/stream` refetches by prefix (`@/lib/live-updates`).

export const projectsQuery = queryOptions({
  queryKey: ["projects"],
  queryFn: async () => {
    // The schema declares no error answer for this route, so look at the status, not `error`.
    const { data, response } = await api.GET("/api/v1/projects");
    if (!response.ok || !data) {
      throw new Error(`could not load the projects: ${String(response.status)}`);
    }
    return data;
  },
});

/** The header badge: every unresolved notification, across projects (the inbox is global). */
export const unresolvedCountQuery = queryOptions({
  queryKey: ["notifications", "count", { resolved: false }],
  queryFn: async () => {
    const { data, error } = await api.GET("/api/v1/notifications/count");
    if (error) {
      throw new Error("could not count the notifications", { cause: error });
    }
    return data.count;
  },
});
