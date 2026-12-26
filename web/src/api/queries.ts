import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";
import type { operations } from "@/api/schema";
import { API_POLL_MS, RUNNER_POLL_MS } from "@/lib/refresh-times";

// Query keys start with the sort of row they show (`runs`, `steps`, `notifications`, `projects`, `tasks`,
// `insights`), so a change hint from `/api/v1/stream` refetches what shows it (`@/lib/refresh-groups`).

export const projectsQuery = queryOptions({
  queryKey: ["projects"],
  queryFn: () => answered(api.GET("/api/v1/projects"), "could not load the projects"),
});

/** The header badge: every unresolved notification, across projects (the inbox is global). */
export const unresolvedCountQuery = queryOptions({
  queryKey: ["notifications", "count", { resolved: false }],
  queryFn: async () => {
    const data = await answered(
      api.GET("/api/v1/notifications", {
        params: { query: { limit: 0 } },
      }),
      "could not count the notifications",
    );
    return data.count;
  },
});

/** How many tasks need you in each project, by its name; a project where none does is not in it. */
export const needsYouCountsQuery = queryOptions({
  queryKey: ["notifications", "needs-you"],
  queryFn: async () => {
    const data = await answered(
      api.GET("/api/v1/needs-you-counts"),
      "could not count what needs you",
    );
    return Object.fromEntries(data.map((found) => [found.project, found.tasks]));
  },
});

/**
 * Home's row of each project with a problem a person must fix (docs/spec/ui-home.md, Home's Inbox): the API decides
 * which. Keyed under `notifications`, as each problem is stored as one: its hints refetch it.
 */
export const problemsToFixQuery = queryOptions({
  queryKey: ["notifications", "problems-to-fix"],
  queryFn: () =>
    answered(api.GET("/api/v1/problems-to-fix"), "could not load the projects' problems"),
});

/**
 * What stops or weakens the project, most severe first (docs/spec/project-problems.md, Project problems): the
 * banner shows the first. Keyed under `notifications`, as each is stored as one, and polled for what changes with
 * no hint (a runner that stops sending its heartbeat).
 */
export function projectProblemsQuery(project: string) {
  return queryOptions({
    queryKey: ["notifications", "problems", project],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/problems", {
          params: { path: { project } },
        }),
        `could not load the problems of ${project}`,
      ),
    refetchInterval: RUNNER_POLL_MS,
  });
}

/** One project with its project-wide settings, as its `.fact/project.yaml` has them now. */
export function projectQuery(name: string) {
  return queryOptions({
    queryKey: ["projects", name],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}", {
          params: { path: { project: name } },
        }),
        `could not load project ${name}`,
      ),
  });
}

/** Each of the project's workflow files (`.fact/workflows/<name>.yaml`), with its settings. */
export function projectWorkflowsQuery(name: string) {
  return queryOptions({
    queryKey: ["projects", name, "workflows"],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/workflows", {
          params: { path: { project: name } },
        }),
        `could not load the workflows of ${name}`,
      ),
  });
}

/**
 * Every project's activity in one read: runs going, tasks next up, PRs merged per day over the last 7 UTC days, failed
 * runs and cost. Under `runs`, as a run starting, ending or merging changes it.
 */
export const projectActivityQuery = queryOptions({
  queryKey: ["runs", "project-activity"],
  queryFn: () =>
    answered(api.GET("/api/v1/project-activity"), "could not load the projects' activity"),
});

export type NotificationQuery = NonNullable<
  operations["list_notifications_api_v1_notifications_get"]["parameters"]["query"]
>;

/**
 * A page of the inbox in `query`'s scope: one project's under the project (a project read, so a viewer and a public
 * view's visitor read it too), else every project's.
 */
async function notificationPage(query: NotificationQuery) {
  const { project, ...rest } = query;
  return project
    ? api.GET("/api/v1/projects/{project}/notifications", {
        params: { path: { project }, query: rest },
      })
    : api.GET("/api/v1/notifications", { params: { query } });
}

/** The inbox: notifications in a scope (a project, or every one), newest first (a page of the list's `items`). */
export function notificationsQuery(query: NotificationQuery) {
  return queryOptions({
    queryKey: ["notifications", "list", query],
    queryFn: async () => {
      const data = await answered(notificationPage(query), "could not load the notifications");
      return data.items;
    },
  });
}

/** Every repository the GitHub App can reach: where a new project's home is picked from. */
export const reachableRepositoriesQuery = queryOptions({
  queryKey: ["github", "repositories"],
  // read again whenever the page gets the focus: the person may have just installed the App in another tab
  refetchOnWindowFocus: "always",
  queryFn: () =>
    answered(api.GET("/api/v1/github/repositories"), "could not list the repositories"),
});

/** Whether a repository's default branch has `.fact/project.yaml`: New project asks the template's options when not. */
export function repositoryConfigQuery(fullName: string) {
  const [owner = "", name = ""] = fullName.split("/");
  return queryOptions({
    queryKey: ["github", "repositories", fullName, "config"],
    queryFn: () =>
      answered(
        api.GET("/api/v1/github/repositories/{owner}/{name}/config", {
          params: { path: { owner, name } },
        }),
      ),
  });
}

/** One notification, whatever the inbox's filter: the item a link (`?item=<id>`) opens, under its project if named. */
export function notificationQuery(id: number, project?: string) {
  return queryOptions({
    queryKey: ["notifications", "one", id, project ?? null],
    queryFn: () =>
      answered(
        project
          ? api.GET("/api/v1/projects/{project}/notifications/{notification_id}", {
              params: { path: { project, notification_id: id } },
            })
          : api.GET("/api/v1/notifications/{notification_id}", {
              params: { path: { notification_id: id } },
            }),
        "could not load the notification",
      ),
  });
}

/** How many notifications match `notificationsQuery`'s filters over every page (the list's `count` alone, `limit=0`): a filter button's count. */
export function notificationCountQuery(query: NotificationQuery) {
  return queryOptions({
    queryKey: ["notifications", "count", query],
    queryFn: async () => {
      const data = await answered(
        notificationPage({ ...query, limit: 0 }),
        "could not count the notifications",
      );
      return data.count;
    },
  });
}

/** One run with its steps and outputs. */
export function runQuery(runId: string) {
  return queryOptions({
    queryKey: ["runs", runId],
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}", {
          params: { path: { run_id: runId } },
        }),
        "could not load the run",
      ),
  });
}

/** Who is signed in (the header's user menu): the provider's name, email and avatar; all null for a local session. */
export const sessionQuery = queryOptions({
  queryKey: ["session"],
  queryFn: () => answered(api.GET("/api/v1/auth/session"), "could not load the session"),
  staleTime: Infinity,
});

/** The fact version and commit the API runs (the version line); polled, as an API restart sends no change hint. */
export const versionQuery = queryOptions({
  queryKey: ["version"],
  queryFn: () => answered(api.GET("/api/v1/version"), "could not load the version"),
  refetchInterval: API_POLL_MS,
});

export function repositorySetupQuery(name: string) {
  return queryOptions({
    queryKey: ["projects", name, "repository-setup"],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/repository-setup", {
          params: { path: { project: name } },
        }),
        `could not read the repository setup of ${name}`,
      ),
  });
}

export function repositoryConfirmationsQuery(name: string) {
  return queryOptions({
    queryKey: ["projects", name, "repository-confirmations"],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/repository-confirmations", {
          params: { path: { project: name } },
        }),
        `could not read the repositories waiting for ${name}`,
      ),
  });
}
