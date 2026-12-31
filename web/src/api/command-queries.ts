import { queryOptions, useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";
import type { ChatCommand } from "@/lib/chat-commands";
import { COMMANDS_STALE_MS } from "@/lib/refresh-times";

// The commands the composer's menu offers (docs/spec/ui-chats.md, The composer: Commands): the last list a session of
// the project's home repository reported, before a chat exists too. A planning chat's alone: AI edit and a gate's chat
// run outside the repository's clone, where its skills are not loaded.

export function commandsQuery(project: string) {
  return queryOptions({
    queryKey: ["projects", project, "commands"],
    queryFn: async () => {
      const data = await answered(
        api.GET("/api/v1/projects/{project}/commands", {
          params: { path: { project } },
        }),
      );
      return data.commands;
    },
    staleTime: COMMANDS_STALE_MS,
  });
}

/** The commands a chat of `project` offers; none without one, or until the list is read. */
export function useChatCommands(project: string | undefined): ChatCommand[] {
  const query = useQuery({
    ...commandsQuery(project ?? ""),
    enabled: project !== undefined,
  });
  return project === undefined ? [] : (query.data ?? []);
}
