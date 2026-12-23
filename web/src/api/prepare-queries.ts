import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { api } from "@/api/client";

// A chat's session prepared before its first message (`fact.api.routers.chat_prepare`; docs/spec/planning-sessions.md,
// Starting): the pool prepares the session the first message will take. A chat a button opened on a task or a gate
// asks as its page opens, since the click shows the intent (`usePrepareOnOpen`); a new chat or a draft at its first
// keystroke, since the Chats tab opens one by itself (`usePrepareOnType`). Asked once per page; the answer (prepared or
// not) changes nothing the page shows, and a refusal or a failure is ignored: the message then prepares its own
// session, as without it. Asking for another chat replaces the person's prepared session in that project.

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

function usePrepare(project: string, target: PrepareTarget) {
  const asked = useRef(false);
  const ask = useMutation({ mutationFn: () => prepare(project, target), retry: false });
  return () => {
    if (asked.current) return;
    asked.current = true;
    ask.mutate();
  };
}

/** The composer's `onChange`, wrapped: its first non-empty text asks to prepare the session, once. */
export function usePrepareOnType(
  project: string,
  target: PrepareTarget,
  onChange: (text: string) => void,
): (text: string) => void {
  const ask = usePrepare(project, target);
  return (text: string) => {
    if (text.trim() !== "") ask();
    onChange(text);
  };
}

/** Ask to prepare the session as the page opens, once (`enabled`: the person may write here). */
export function usePrepareOnOpen(project: string, target: PrepareTarget, enabled = true): void {
  const ask = usePrepare(project, target);
  useEffect(() => {
    if (enabled) ask();
  }, [enabled, ask]);
}
