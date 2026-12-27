import type { Schemas } from "@/api/client";
import { http, server } from "@/test/server";

// The API a button's chat starts through (`useChatStart`), for the tests of the cards and pages holding the button: each
// returns the messages sent.

function started(project: string, runId: string, workflow: string): Schemas["RunStarted"] {
  return { run_id: runId, project, workflow_id: "wf", workflow_type: workflow };
}

export const EDIT_KEY = "fact:acme/edit-1";

/** AI edit, `edit` the one the project has. */
export function serveEditStart(edit: Schemas["CurrentEdit"] = { state: "none" }) {
  const sent: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/edit", ({ response }) => response(200).json(edit)),
    http.post("/api/v1/projects/{project}/edit", async ({ params, request, response }) => {
      sent.push((await request.json()).message);
      const run = started(params.project, "e1", "edit");
      return response(201).json({ key: EDIT_KEY, run, resumed: false });
    }),
  );
  return sent;
}

/** A task's chat. */
export function servePlanStart() {
  const sent: string[] = [];
  server.use(
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/plan",
      async ({ params, request, response }) => {
        sent.push((await request.json())?.message ?? "");
        return response(201).json({ key: params.key, run: started(params.project, "p1", "plan") });
      },
    ),
  );
  return sent;
}

/** A new planning chat, with no chat of the project open. */
export function serveSessionStart(key: string) {
  const sent: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) => response(200).json([])),
    http.post(
      "/api/v1/projects/{project}/planning-sessions",
      async ({ params, request, response }) => {
        sent.push((await request.json()).message);
        return response(201).json({ key, run: started(params.project, "p7", "plan") });
      },
    ),
  );
  return sent;
}
