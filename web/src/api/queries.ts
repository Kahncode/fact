import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import type { operations } from "@/api/schema";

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

/** One project with its project-wide settings, as its `.fact/project.yaml` has them now. */
export function projectQuery(name: string) {
  return queryOptions({
    queryKey: ["projects", name],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{name}", {
        params: { path: { name } },
      });
      if (error) {
        throw new Error(`could not load project ${name}`, { cause: error });
      }
      return data;
    },
  });
}

/** Each of the project's workflow files (`.fact/workflows/<name>.yaml`), with its settings. */
export function projectWorkflowsQuery(name: string) {
  return queryOptions({
    queryKey: ["projects", name, "workflows"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{name}/workflows", {
        params: { path: { name } },
      });
      if (error) {
        throw new Error(`could not load the workflows of ${name}`, { cause: error });
      }
      return data;
    },
  });
}

export type NotificationQuery = NonNullable<
  operations["list_notifications_api_v1_notifications_get"]["parameters"]["query"]
>;

/** The inbox: notifications in a scope (a project, or every one), newest first. */
export function notificationsQuery(query: NotificationQuery) {
  return queryOptions({
    queryKey: ["notifications", "list", query],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/notifications", { params: { query } });
      if (error) {
        throw new Error("could not load the notifications", { cause: error });
      }
      return data;
    },
  });
}

/** One notification, whatever the inbox's filter: the item a link (`?item=<id>`) opens. */
export function notificationQuery(id: number) {
  return queryOptions({
    queryKey: ["notifications", "one", id],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/notifications/{notification_id}", {
        params: { path: { notification_id: id } },
      });
      if (error) {
        throw new Error("could not load the notification", { cause: error });
      }
      return data;
    },
  });
}

/** How many notifications `notificationsQuery` would list with the same filters: a filter button's count. */
export function notificationCountQuery(query: NotificationQuery) {
  return queryOptions({
    queryKey: ["notifications", "count", query],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/notifications/count", { params: { query } });
      if (error) {
        throw new Error("could not count the notifications", { cause: error });
      }
      return data.count;
    },
  });
}

/** One run with its steps and outputs. */
export function runQuery(runId: string) {
  return queryOptions({
    queryKey: ["runs", runId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (error) {
        throw new Error("could not load the run", { cause: error });
      }
      return data;
    },
  });
}
