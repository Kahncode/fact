import type { Schemas } from "@/api/client";
import { inboxPage } from "@/components/inbox/inbox.server.fixtures";
import { notification, task, taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

// Both homes from seeded API answers: `acme` has a question waiting, a run going and one closed task.

function project(fields: Partial<Schemas["ProjectOut"]>): Schemas["ProjectOut"] {
  return {
    id: 1,
    name: "acme",
    home_repo: "example/acme",
    status: "active",
    repositories: [],
    paused: false,
    visibility: "private",
    access: "write",
    open_runs: 0,
    quiet: false,
    first_sync_requested: false,
    ...fields,
  };
}

const WEEK: Schemas["ProjectInsights"] = {
  project: "demo",
  first_day: "2026-11-23",
  last_day: "2026-11-29",
  no_full_day_yet: false,
  runs: 7,
  days: [{ day: "2026-11-29", auto_merged: 1, human_review: 0, failed: 1, other: 0 }],
  merged_days: [{ day: "2026-11-29", no_person: 1, needed_person: 0 }],
  cost_days: [],
  action_days: [],
  tasks_done: 3,
  cost_usd: "12.40",
  cost_unknown_steps: 0,
  cost_per_task_usd: "4.1333",
  needed_person_share: 0.5,
  auto_merged_share: 1,
  stages: [],
  tokens: { uncached_input: 0, cache_read: 0, cache_write: 0, output: 0 },
  models: [],
};

const CLOSED = task({
  key: "gh:acme/app#20",
  id: "20",
  title: "Copy buttons",
  state: "closed",
  queue: null,
  position: null,
  close_reason: "completed",
  closed_at: "2026-11-29T10:00:00Z",
  totals: {
    runs: 2,
    machine_seconds: 1500,
    human_wait_seconds: 600,
    cost_usd: "1.75",
    cost_unknown_steps: 1,
  },
});

/** Next up, as the API gives it. */
const NEXT = [
  task({ key: "gh:acme/app#5", id: "5", title: "First up", queue: "next", position: 1 }),
  task({ key: "gh:acme/app#6", id: "6", title: "Second up", queue: "next", position: 2 }),
  task({
    key: "gh:acme/app#7",
    id: "7",
    title: "After the first",
    state: "blocked",
    queue: "held",
    position: null,
    task_hold: "dependency",
    blocked_by: ["gh:acme/app#5"],
    optimistic_position: 3,
    after: ["gh:acme/app#5"],
  }),
];

const ACTIVITY = {
  running: 0,
  paused: 0,
  next_up: 0,
  failed_runs: 0,
  cost_usd: "0",
  cost_unknown_steps: 0,
};

function activity(name: string, fields: Partial<Schemas["ProjectActivity"]>) {
  const days = ["23", "24", "25", "26", "27", "28", "29"].map((day) => ({
    day: `2026-11-${day}`,
    change_sets: 0,
  }));
  return { ...ACTIVITY, project: name, merged_days: days, ...fields };
}

type Run = NonNullable<Schemas["TaskOut"]["last_run"]>;

/** A task with a run going, at Implement unless `run` says otherwise. */
export function going(fields: Partial<Schemas["TaskOut"]>, run: Partial<Run> = {}) {
  return task({
    state: "running",
    queue: "running",
    position: null,
    last_run: {
      id: "a",
      status: "running",
      outcome: null,
      created_at: "2026-11-29T09:00:00Z",
      started_at: "2026-11-29T09:00:00Z",
      stage: { id: "implement", label: "Implement", status: "running" },
      ...run,
    },
    ...fields,
  });
}

interface InFlight {
  running?: Schemas["TaskOut"][];
  paused?: Schemas["TaskOut"][];
  next?: Schemas["TaskOut"][];
  /** Those running that wait on a person: listed unless the filter leaves them out. */
  asking?: Schemas["TaskOut"][];
}

/** Answer the task list as the API does: each group's first tasks and how many it has; return each Finished request. */
export function seedTasks({ running = [], paused = [], next = [], asking = [] }: InFlight) {
  const finished: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ params, query, response }) => {
      if (query.get("scope") === "closed") {
        finished.push(`${params.project} limit=${query.get("limit") ?? ""}`);
        return response(200).json(taskPage(params.project === "acme" ? [CLOSED] : []));
      }
      const all = query.get("needs_you") === "false" ? running : [...asking, ...running];
      const groups: Partial<Record<string, Schemas["TaskOut"][]>> = { running: all, paused, next };
      const found = groups[query.get("queue_group") ?? ""] ?? [];
      return response(200).json(taskPage(found.slice(0, Number(query.get("limit"))), found.length));
    }),
  );
  return finished;
}

const ITEMS = [notification({ id: 4, task_key: "gh:acme/app#1", run_id: "q", title: "question" })];

/** Answer both inboxes with these items' rows; return the project of each read (null: every one) and its query. */
export function seedInbox(
  items: Parameters<typeof inboxPage>[0],
  tasks: Parameters<typeof inboxPage>[1] = [],
): [project: string | null, query: string][] {
  const reads: [string | null, string][] = [];
  server.use(
    http.get("/api/v1/inbox", ({ request, response }) => {
      reads.push([null, new URL(request.url).search]);
      return response(200).json(inboxPage(items, tasks, new URL(request.url).searchParams));
    }),
    // one project's, under the project: what its home reads, whoever reads the project
    http.get("/api/v1/projects/{project}/inbox", ({ params, request, response }) => {
      reads.push([params.project, new URL(request.url).search]);
      return response(200).json(inboxPage(items, tasks, new URL(request.url).searchParams));
    }),
  );
  return reads;
}

/** Seed the API; return the query of every Finished request and every read of an inbox, in order. */
export function seed(): { finished: string[]; inbox: ReturnType<typeof seedInbox> } {
  const finished = seedTasks({
    running: [going({ key: "gh:acme/app#2", id: "2", title: "Busy task" })],
    asking: [going({ key: "gh:acme/app#1", id: "1", title: "Asks" }, { id: "q" })],
    next: NEXT,
  });
  const inbox = seedInbox(ITEMS);
  server.use(
    http.get("/api/v1/project-activity", ({ response }) =>
      response(200).json([
        activity("acme", {
          running: 2,
          paused: 1,
          next_up: 1,
          merged_days: [{ day: "2026-11-29", change_sets: 3 }],
        }),
        activity("shop", {}),
      ]),
    ),
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        project({}),
        project({ id: 2, name: "shop", home_repo: "example/shop" }),
      ]),
    ),
    http.get("/api/v1/needs-you-counts", ({ response }) =>
      response(200).json([{ project: "acme", tasks: 1 }]),
    ),
    http.get("/api/v1/problems-to-fix", ({ response }) => response(200).json([])),
    http.get("/api/v1/chats", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/insights", ({ response }) =>
      response(200).json({ ...WEEK, project: "acme" }),
    ),
  );
  return { finished, inbox };
}
