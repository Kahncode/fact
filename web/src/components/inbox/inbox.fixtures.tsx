import { screen } from "@testing-library/react";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Inbox } from "@/components/inbox/inbox";
import { notification, runDetail, step, task, taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

// The Inbox's tests share this: an API holding their items, and the Inbox open on one.

type Item = Schemas["NotificationOut"];

export const STEP = step({ run_id: "r1", stage_id: "checks", executor: "shell" });
const TASK = task({
  key: "gh:Kahncode/fact#30",
  id: "30",
  title: "Plan the login",
  priority: "high",
});

/** The Inbox of `demo`, or with `home` of every project, open on `item`. */
export function OpenInbox({ item, home = false }: { item?: number; home?: boolean }) {
  const [selected, setSelected] = useState<number | undefined>(item);
  return (
    <Inbox
      project={home ? undefined : "demo"}
      selected={selected}
      onSelect={(id) => {
        setSelected(id);
      }}
    />
  );
}

// The items marked read, in order (`serve` empties it).
export const reads: number[] = [];

// An API holding `items`: lists and counts them by the filters the inbox sends, and records what is posted.
export function serve(items: Item[], project: Partial<Schemas["ProjectOut"]> = {}) {
  reads.length = 0;
  const posted: { path: string; body?: unknown }[] = [];
  const shown = (query: URLSearchParams) =>
    items.filter(
      (item) =>
        (query.get("resolved") === "all" ||
          (item.resolved_at === null) === (query.get("resolved") !== "true")) &&
        (!query.get("notification_type") ||
          item.notification_type === query.get("notification_type")),
    );
  const set = (id: number, fields: Partial<Item>) => {
    const at = items.findIndex((item) => item.id === id);
    const changed = { ...notification({ id }), ...items[at], ...fields };
    items[at] = changed;
    return changed;
  };
  const page = (request: Request) => {
    const query = new URL(request.url).searchParams;
    const found = shown(query);
    return { items: query.get("limit") === "0" ? [] : found, count: found.length };
  };
  const one = (id: number) => items.find((item) => item.id === id) ?? notification({ id });
  server.use(
    // every project's (Home), and one project's under it (a project's tab)
    http.get("/api/v1/problems-to-fix", ({ response }) => response(200).json([])),
    http.get("/api/v1/notifications", ({ request, response }) => response(200).json(page(request))),
    http.get("/api/v1/projects/{project}/notifications", ({ request, response }) =>
      response(200).json(page(request)),
    ),
    http.get("/api/v1/notifications/{notification_id}", ({ params, response }) =>
      response(200).json(one(Number(params.notification_id))),
    ),
    http.get("/api/v1/projects/{project}/notifications/{notification_id}", ({ params, response }) =>
      response(200).json(one(Number(params.notification_id))),
    ),
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        {
          id: 1,
          name: "demo",
          home_repo: "Kahncode/fact",
          status: "active",
          path: null,
          paused: false,
          repositories: [],
          held: [],
          visibility: "private",
          access: "write",
          open_runs: 0,
          quiet: false,
          first_sync_requested: false,
          starved: false,
          ...project,
        },
      ]),
    ),
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      response(200).json(runDetail({ id: params.run_id })),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([TASK])),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({
        ...TASK,
        body: "The plan.",
        acceptance_criteria: [],
        runs: [],
        needs: null,
        can_benchmark: false,
      }),
    ),
    http.post("/api/v1/notifications/{notification_id}/read", ({ params, response }) => {
      reads.push(Number(params.notification_id));
      return response(200).json(
        set(Number(params.notification_id), { read_at: "2026-11-29T10:00:00Z" }),
      );
    }),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      posted.push({ path: `gate ${params.run_id} ${params.gate_id}`, body: await request.json() });
      set(1, { resolved_at: "2026-11-29T10:00:00Z" }); // the run recorded the answer
      return response(200).json({ run_id: params.run_id, human_touches: 1 });
    }),
  );
  return posted;
}

export const unresolvedList = () => screen.findByRole("list", { name: "Items" });

// A task a run filed on its own: an idea nobody asked for, or one a person already triaged.
export function serveFiled(fields: Partial<Schemas["TaskDetail"]>) {
  const filed = notification({
    id: 4,
    notification_type: "task_filed",
    informs: true,
    gate_id: null,
    severity: "info",
    title: "Plan the login",
    body: "Filed by a run.",
    dedupe_key: "r1:task_filed:gh:Kahncode/fact#30",
    created_at: new Date().toISOString(),
  });
  serve([filed]);
  const dropped: unknown[] = [];
  const detail = {
    ...TASK,
    body: "",
    acceptance_criteria: [],
    runs: [],
    needs: null,
    can_benchmark: false,
    ...fields,
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([detail])),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json(detail),
    ),
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/drop",
      async ({ params, request, response }) => {
        dropped.push([params.key, await request.json()]);
        return response(200).json({ ...detail, state: "closed", close_reason: "not_planned" });
      },
    ),
  );
  return dropped;
}
