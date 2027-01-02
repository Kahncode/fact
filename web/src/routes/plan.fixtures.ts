import { fireEvent, screen, within } from "@testing-library/react";

import type { Schemas } from "@/api/client";
import { noRequests } from "@/test/chat-requests";
import { runDetail, step, taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

export const KEY = "fact:acme/plan-1";
const DIFF = [
  "diff --git a/spec/12-integrations.md b/spec/12-integrations.md",
  "--- a/spec/12-integrations.md",
  "+++ b/spec/12-integrations.md",
  "@@ -1,2 +1,3 @@ Webhooks",
  "-A failed delivery is dropped.",
  "+A failed delivery retries up to 5 times,",
  "+then is parked for a person.",
].join("\n");
export const RUN = runDetail({
  task_key: KEY,
  workflow_type: "plan",
  trigger: "plan",
  status: "running",
  cost_usd: "0.42",
  steps: [
    step({
      stage_id: "checkpoint",
      executor: "shell",
      status: "finished",
      ended_at: "2026-11-29T08:05:00Z",
      outputs: {
        pushed: {},
        changes: [{ repo: "acme/app", path: "spec/12-integrations.md", status: "M", diff: DIFF }],
      },
    }),
  ],
});
export const TASK: Schemas["TaskDetail"] = {
  key: KEY,
  id: "plan-1",
  title: "Export items as CSV",
  state: "planned",
  blocked_by: [],
  labels: [],
  type: "feature",
  complexity: "standard",
  priority: "medium",
  depends_on: [],
  parent: null,
  sub_issues: [],
  url: null,
  failed_runs: 0,
  waits_on_hidden: false,
  hold_detail: "",
  task_hold_detail: "",
  body: "Export items as CSV",
  acceptance_criteria: [],
  can_benchmark: false,
  runs: [RUN],
};
export const PROPOSAL = {
  commit_title: "docs(spec): items export as CSV",
  create: [
    { ref: "parent", title: "feat: export items as CSV", labels: ["type:epic"], ready: false },
    {
      ref: "route",
      title: "feat(api): the CSV route",
      body: "## Goal\n\nThe route.",
      acceptance_criteria: ["it answers CSV"],
      parent: "parent",
      depends_on: ["parent"],
      ready: true,
    },
  ],
  edit: [],
  close: [],
};
export const SESSION: Schemas["SessionStatus"] = {
  stage_id: "plan",
  state: "waiting",
  turns: 2,
  reply: "Here is a breakdown.",
  output: PROPOSAL,
  can_apply: false,
  plan_complete: false,
  can_commit: false,
  joins_turn: false,
  saving: false,
};
/** What the agent asks: a decision, a question that takes several options, and an open one. */
export const QUESTIONS: Schemas["ChatQuestion"][] = [
  {
    text: "Export archived items too?",
    several: false,
    options: [
      { label: "No", meaning: "They are rarely needed.", recommended: true },
      { label: "Yes", meaning: "The file holds everything.", recommended: false },
    ],
  },
  {
    text: "Which columns?",
    several: true,
    options: [
      { label: "Name", meaning: "What people search by.", recommended: true },
      { label: "Owner", meaning: "Who to ask.", recommended: true },
      { label: "Size", meaning: "In bytes.", recommended: false },
    ],
  },
  { text: "Who reads the file?", several: false, options: [] },
];
export const COMPLETE: Schemas["SessionStatus"] = {
  ...SESSION,
  plan_complete: true,
  can_commit: true,
};
export const PR_URL = "https://github.com/acme/app/pull/12";
export const MERGE: Schemas["ActionStep"] = {
  step_id: "merge",
  label: "Merge once GitHub's rules allow it",
  state: "running",
  started_at: "2026-11-29T08:11:00Z",
};
export const TASKS: Schemas["ActionStep"] = {
  step_id: "tasks",
  label: "Write the tasks",
  state: "pending",
};
/** Commit plan's steps before its merge: the spec saved, the PR opened. */
export const OPENED: Schemas["ActionStep"][] = [
  { step_id: "land", label: "Save the spec", state: "passed", result: "pushed 1 spec file" },
  {
    step_id: "open_pr",
    label: "Open the PR",
    state: "passed",
    result: "opened #12",
    url: PR_URL,
  },
];
/** Commit plan, its PR opened, waiting to merge it. */
export const COMMITTING: Schemas["ActionProgress"] = {
  label: "Commit plan",
  started_at: "2026-11-29T08:10:00Z",
  prs: [],
  steps: [...OPENED, MERGE, TASKS],
};
const MESSAGES: Schemas["MessageOut"][] = [
  {
    id: 1,
    run_id: "r1",
    stage_id: "plan",
    author_type: "agent",
    author: "Plan",
    source: "session",
    questions: [],
    answers: [],
    key: "m1",
    files: [],
    files_deleted: false,
    body: "Archived items too: the spec does not say.",
    at: "2026-11-29T08:01:00Z",
  },
];
/** Who is signed in, as `GET /auth/session` says. */
export const ADA: Schemas["SessionOut"] = {
  auth_class: "user",
  author: "ada",
  factory_admin: false,
  can_invite: false,
};
export const OK = { run_id: "r1", human_touches: 1 };
/** What Send answers: taken at once, not queued. */
export const SENT = { ...OK, queued: false, replaced: false };
export const STARTED = {
  project: "acme",
  run_id: "r2",
  workflow_id: "run-2",
  workflow_type: "plan",
};

export function output(
  output_type: Schemas["OutputType"],
  data: Record<string, unknown>,
): Schemas["OutputOut"] {
  return {
    output_type,
    key: output_type,
    data,
    pushed: true,
    state: null,
    url: null,
    created_at: "2026-11-29T08:10:00Z",
    updated_at: "2026-11-29T08:10:00Z",
  };
}

/**
 * Serve the session task and its planning run (`run`), waiting for the person with `session`; record each action the
 * page posts (`commit`, `pause`, `discard` or `end` of the draft, `messages` with its text or its answers) and each edit of the proposal.
 */
export function serve(
  session: Schemas["SessionStatus"] = SESSION,
  run: Schemas["RunDetail"] = RUN,
) {
  const calls: string[] = [];
  const edits: unknown[] = [];
  const sent: string[] = [];
  const answered: unknown[] = [];
  server.use(
    http.get("/api/v1/auth/session", ({ response }) => response(200).json(ADA)),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, runs: [run] }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) => response(200).json(session)),
    noRequests,
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json(MESSAGES)),
    http.get("/api/v1/projects/{project}/commands", ({ response }) =>
      response(200).json({ harness: null, commands: [] }),
    ),
    http.put("/api/v1/runs/{run_id}/session/output", async ({ request, response }) => {
      edits.push(((await request.json()) as { output: unknown }).output);
      return response(200).json(OK);
    }),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      const { text, answers = [] } = await request.json();
      if (answers.length > 0) answered.push(answers);
      else sent.push(text);
      return response(200).json(SENT);
    }),
    ...(["commit", "pause"] as const).map((action) =>
      http.post(`/api/v1/runs/{run_id}/session/${action}`, ({ response }) => {
        calls.push(action);
        return response(200).json(OK);
      }),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/discard", ({ response }) => {
      calls.push("discard");
      return response(200).json({ run_id: run.id, cancelled: true, deleted_branches: [] });
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/end", ({ response }) => {
      calls.push("end");
      return response(200).json({ run_id: run.id, cancelled: true, deleted_branches: [] });
    }),
  );
  return { calls, edits, sent, answered };
}

export function card(title: string) {
  return within(screen.getByRole("list", { name: "Proposed tasks" })).getByRole("listitem", {
    name: title,
  });
}

export async function tooltipOf(button: HTMLElement): Promise<string | null> {
  const target = button.closest<HTMLElement>("[tabindex='0']");
  if (!target) return null;
  fireEvent.focus(target);
  const tip = await screen.findByRole("tooltip");
  return tip.textContent;
}
