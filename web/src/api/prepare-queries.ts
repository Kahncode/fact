import { useMutation } from "@tanstack/react-query";
import { useRef } from "react";

import { api } from "@/api/client";

// A chat's session prepared while the person types (`fact.api.routers.chat_prepare`): the composer's first keystroke
// asks the project's pool to prepare the session its first message will take. Asked once per composer; the answer
// (prepared or not) changes nothing the page shows, and a refusal or a failure is ignored: the message then prepares
// its own session, as without it.

/** What to prepare: the person's planning chat (new, or a draft's `taskKey`), or the project's AI edit. */
export type PrepareTarget = { chat: "plan"; taskKey?: string | undefined } | { chat: "edit" };

async function prepare(project: string, target: PrepareTarget): Promise<void> {
  const path = { params: { path: { project } } };
  if (target.chat === "edit") await api.POST("/api/v1/projects/{project}/edit/prepare", path);
  else
    await api.POST("/api/v1/projects/{project}/chat/prepare", {
      ...path,
      body: { task_key: target.taskKey ?? null },
    });
}

/** The composer's `onChange`, wrapped: its first non-empty text asks to prepare the session, once. */
export function usePrepareOnType(
  project: string,
  target: PrepareTarget,
  onChange: (text: string) => void,
): (text: string) => void {
  const asked = useRef(false);
  const ask = useMutation({ mutationFn: () => prepare(project, target), retry: false });
  return (text: string) => {
    if (!asked.current && text.trim() !== "") {
      asked.current = true;
      ask.mutate();
    }
    onChange(text);
  };
}
