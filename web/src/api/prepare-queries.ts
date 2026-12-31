import { useMutation } from "@tanstack/react-query";
import { useRef } from "react";

import { api } from "@/api/client";

// A chat's session prepared before its first message (`fact.api.routers.chat_prepare`; docs/spec/planning-sessions.md,
// Starting): the pool prepares the session the first message will take. Asked at the first keystroke
// (`usePrepareOnType`), since the Chats tab opens a new chat by itself; a chat a button starts needs none, as the click
// sends its message. Asked once per page; the answer (prepared or not) changes nothing the page shows, and a refusal or
// a failure is ignored: the message then prepares its own session, as without it. Asking for another chat replaces the
// person's prepared session in that project.

/** What to prepare: a planning chat (new, or a task's `taskKey`), the project's AI edit, or a gate's chat. */
export type PrepareTarget =
  | { chat: "plan"; taskKey?: string | undefined }
  | { chat: "edit" }
  | { chat: "gate"; runId: string; gateId: string };

async function prepare(project: string, target: PrepareTarget): Promise<void> {
  const path = { params: { path: { project } } };
  if (target.chat === "edit") await api.POST("/api/v1/projects/{project}/edit/prepare", path);
  else if (target.chat === "gate")
    await api.POST("/api/v1/runs/{run_id}/gates/{gate_id}/chat/prepare", {
      params: { path: { run_id: target.runId, gate_id: target.gateId } },
    });
  else
    await api.POST("/api/v1/projects/{project}/chat/prepare", {
      ...path,
      body: { task_key: target.taskKey ?? null },
    });
}

function usePrepare(project: string, target: PrepareTarget | undefined) {
  const asked = useRef(false);
  const ask = useMutation({
    mutationFn: (what: PrepareTarget) => prepare(project, what),
    retry: false,
  });
  return () => {
    if (asked.current || !target) return;
    asked.current = true;
    ask.mutate(target);
  };
}

/** The composer's `onChange`, wrapped: its first non-empty text asks to prepare the session, once; with no target, nothing. */
export function usePrepareOnType(
  project: string,
  target: PrepareTarget | undefined,
  onChange: (text: string) => void,
): (text: string) => void {
  const ask = usePrepare(project, target);
  return (text: string) => {
    if (text.trim() !== "") ask();
    onChange(text);
  };
}
