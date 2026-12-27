import { useLocation, type HistoryState } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { EditChat } from "@/routes/edit";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

export const KEY = "fact:acme/edit-1";
const DIFF = [
  "diff --git a/.fact/project.yaml b/.fact/project.yaml",
  "--- a/.fact/project.yaml",
  "+++ b/.fact/project.yaml",
  "@@ -1 +1 @@",
  '-fact: "~0.4"',
  '+fact: "~0.5"',
].join("\n");
export const RUN = runDetail({
  id: "r1",
  task_key: KEY,
  workflow_type: "edit",
  trigger: "plan",
  status: "running",
  steps: [
    step({
      stage_id: "checkpoint",
      executor: "shell",
      status: "finished",
      outputs: {
        pushed: {},
        changes: [{ repo: "acme/home", path: ".fact/project.yaml", status: "M", diff: DIFF }],
      },
    }),
  ],
});
export const WAITING: Schemas["SessionStatus"] = {
  stage_id: "edit",
  state: "waiting",
  turns: 1,
  reply: "",
  can_apply: false,
  plan_complete: false,
  can_commit: false,
  joins_turn: false,
  saving: false,
  discussing: false,
  output: { title: "chore: raise the fact range", summary: "To 0.5." },
};
export const PR = {
  repo: "acme/home",
  number: 7,
  url: "https://github.com/acme/home/pull/7",
  state: "open" as const,
};
const OK = { run_id: "r1", human_touches: 1 };
/** The PR's title and body the agent wrote, stored as the run's `proposal` output. */
export const DESCRIBED: Schemas["OutputOut"] = {
  output_type: "proposal",
  key: "proposal",
  data: { title: "chore: raise the fact range", body: "To 0.5." },
  pushed: true,
  state: null,
  url: null,
  created_at: "2026-11-29T08:10:00Z",
  updated_at: "2026-11-29T08:10:00Z",
};

/** Serve the project's edit and its run, the session `session`; record what the page posts. */
export function serve(first: Schemas["CurrentEdit"], session = WAITING, run = RUN) {
  let edit = first;
  const calls: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/edit", ({ response }) => response(200).json(edit)),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) => response(200).json(session)),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json([])),
    http.post("/api/v1/runs/{run_id}/session/commit", ({ response }) => {
      calls.push("open pr");
      return response(200).json(OK);
    }),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      calls.push(`send "${(await request.json()).text}"`);
      return response(200).json({ ...OK, queued: false, replaced: false });
    }),
    http.post("/api/v1/projects/{project}/edit/discard", ({ response }) => {
      calls.push("discard");
      edit = { ...edit, state: "ended" };
      return response(200).json({ run_id: "r1", cancelled: false, deleted_branches: [] });
    }),
    http.post("/api/v1/projects/{project}/edit", async ({ request, response }) => {
      calls.push(`start "${(await request.json()).message}"`);
      if (edit.state === "draft") {
        edit = { ...edit, state: "running", run_id: "r2" };
        run = { ...RUN, id: "r2" };
      }
      const started = { run_id: "r2", workflow_id: "w", workflow_type: "edit" };
      return response(201).json({
        key: KEY,
        run: { ...started, project: "acme" },
        resumed: false,
      });
    }),
  );
  return calls;
}

export const CHATS = "/projects/acme/chats/";

/** The chat of the address's key, as Chats opens it. */
export function Opened() {
  const key = decodeURIComponent(useLocation().pathname.slice(CHATS.length));
  return <EditChat project="acme" chatKey={key} />;
}

/** Opens the project's AI edit, `chats/edit`, with what the navigation hands over. */
export function openChat(state?: HistoryState) {
  return renderWithRouter(<Opened />, `${CHATS}edit`, state).router;
}
