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

/** A project's unresolved notifications: its row on the Projects page. */
export function projectUnresolvedQuery(name: string) {
  return queryOptions({
    queryKey: ["notifications", "count", { project: name, resolved: false }],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/notifications/count", {
        params: { query: { project: name } },
      });
      if (error) {
        throw new Error(`could not count the notifications of ${name}`, { cause: error });
      }
      return data.count;
    },
  });
}

const WEEK_MS = 7 * 86_400_000;

/** A project's numbers over the last 7 days (runs created since), from its insights. */
export function projectWeekQuery(name: string) {
  return queryOptions({
    queryKey: ["insights", name, "7d"],
    queryFn: async () => {
      const from = new Date(Date.now() - WEEK_MS).toISOString();
      const { data, error } = await api.GET("/api/v1/projects/{project}/insights", {
        params: { path: { project: name }, query: { from } },
      });
      if (error) {
        throw new Error(`could not load the numbers of ${name}`, { cause: error });
      }
      return data;
    },
  });
}

/** Every repository the GitHub App can reach: where a new project's home is picked from. */
export const reachableRepositoriesQuery = queryOptions({
  queryKey: ["github", "repositories"],
  queryFn: async () => {
    // The schema declares no error answer for this route, so look at the status, not `error`.
    const { data, response } = await api.GET("/api/v1/github/repositories");
    if (!response.ok || !data) {
      throw new Error(`could not list the repositories: ${String(response.status)}`);
    }
    return data;
  },
});
