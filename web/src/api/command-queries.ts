import { queryOptions, useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";
import type { ChatCommand } from "@/lib/chat-commands";
import { useSessionVariant } from "@/lib/session-variant";

// The commands the composer's menu offers (docs/spec/ui-chats.md, The composer: Commands): the last list a session of
// the project's home repository reported, before a chat exists too. A planning chat's alone: AI edit and a gate's chat
// run outside the repository's clone, where its skills are not loaded.

const STALE_MS = 60_000; // a new chat's report replaces it; nothing waits on a fresher one

export function commandsQuery(project: string) {
  return queryOptions({
    queryKey: ["projects", project, "commands"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/commands", {
        params: { path: { project } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data.commands;
    },
    staleTime: STALE_MS,
  });
}

/** The commands of a planning chat of `project`; none on another session page, or until the list is read. */
export function useChatCommands(project: string | undefined): ChatCommand[] {
  const planning = useSessionVariant() === "planning";
  const query = useQuery({
    ...commandsQuery(project ?? ""),
    enabled: planning && project !== undefined,
  });
  return planning ? (query.data ?? []) : [];
}
