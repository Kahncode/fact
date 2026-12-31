import { useLocation } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { ResultsChatPage } from "@/components/results-chat/results-chat";
import type { Access } from "@/lib/access";
import { noRequests } from "@/test/chat-requests";
import { runDetail, step } from "@/test/fixtures";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A comparison's chat as the API serves it, its run waiting for the person, for the tests of its page.

export const KEY = "fact:acme/results-comparison.12.1";
const DIFF = "@@ -1 +1 @@\n-sonnet: { probability: 0 }\n+sonnet: { probability: 0.2 }";
const RUN = runDetail({
  id: "r1",
  task_key: KEY,
  workflow_type: "chat",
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
export const CHAT: Schemas["ResultsChat"] = {
  project: "acme",
  subject: "comparison",
  name: "12",
  title: "sonnet and haiku against default",
  key: KEY,
  state: "running",
  run_id: "r1",
};
export const RUN_MORE: Schemas["EndingOffer"] = {
  name: "run_more",
  label: "Run more: 12 runs",
  text: "Go from 1 to 3 runs each.",
  runs: 12,
  changes: false,
};
export const TRY_LIVE: Schemas["EndingOffer"] = {
  name: "try_live",
  label: "Try on live runs",
  text: "Give `sonnet` 20% of the live runs.",
  changes: true,
};
const SESSION: Schemas["SessionStatus"] = {
  stage_id: "chat",
  state: "waiting",
  turns: 1,
  reply: "",
  can_apply: false,
  plan_complete: false,
  can_commit: false,
  joins_turn: false,
  saving: false,
};

export function said(fields: Partial<Schemas["MessageOut"]>): Schemas["MessageOut"] {
  return {
    id: 1,
    run_id: "r1",
    author_type: "person",
    author: "Ada",
    source: "session",
    body: "Run more.",
    at: "2026-12-10T10:00:00Z",
    stage_id: null,
    questions: [],
    answers: [],
    key: "m1",
    files: [],
    files_deleted: false,
    ...fields,
  };
}

/** Serve the chat, its run (`changed`: its work branch changes `.fact/`) and its session; record what the page posts. */
export function serve(
  chat: Partial<Schemas["ResultsChat"]>,
  session: Partial<Schemas["SessionStatus"]> = {},
  messages: Schemas["MessageOut"][] = [],
  { changed = false, ...fields }: Partial<Schemas["RunDetail"]> & { changed?: boolean } = {},
) {
  const calls: unknown[] = [];
  const run = {
    ...RUN,
    status: chat.state === "ended" ? "finished" : "running",
    steps: changed ? RUN.steps : [],
    ...fields,
  } as const;
  server.use(
    http.get("/api/v1/projects/{project}/results-chat", ({ response }) =>
      response(200).json({ ...CHAT, ...chat }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) =>
      response(200).json({ ...SESSION, ...session }),
    ),
    noRequests,
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json(messages)),
    http.post("/api/v1/runs/{run_id}/ending/start", async ({ request, response }) => {
      calls.push({ start: await request.json() });
      return response(200).json({ comparison: 13, runs: 12 });
    }),
    http.post("/api/v1/runs/{run_id}/ending/change", async ({ request, response }) => {
      calls.push({ change: await request.json() });
      return response(200).json({ run_id: "r1" });
    }),
  );
  return calls;
}

function Opened() {
  const key = decodeURIComponent(useLocation().pathname.split("/").at(-1) ?? "");
  return <ResultsChatPage project="acme" chatKey={key} />;
}

export function openChat(access: Access = "admin") {
  const path = `/projects/acme/chats/${encodeURIComponent(KEY)}`;
  return renderWithRouter(asSignedIn(access, <Opened />), path);
}
