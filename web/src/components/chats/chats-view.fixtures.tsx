import { screen, within } from "@testing-library/react";

import type { Schemas } from "@/api/client";
import { ChatsView } from "@/components/chats/chats-view";
import type { Chat } from "@/components/chats/model";
import { KEY, serve } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The Chats view with a planning chat open, for the tests of its page beside its list.

/** Open the chat of `run` and `session`, which the list, read once, has in `state`; how often the list was asked. */
export function openInList(
  session: Schemas["SessionStatus"],
  run: Schemas["RunDetail"],
  state: Chat["state"],
) {
  const served = serve(session, run);
  let asked = 0;
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) => {
      asked += 1;
      const chat: Chat = {
        key: KEY,
        title: "Export items as CSV",
        project: "acme",
        workflow: "plan",
        state,
        run_id: run.id,
        last_message: "Archived items too",
        last_author_type: "agent",
        last_at: "2026-11-29T08:01:00Z",
        unread: false,
      };
      return response(200).json([chat]);
    }),
  );
  renderWithRouter(
    <ChatsView
      project="acme"
      opened={{ project: "acme", key: KEY }}
      search={{}}
      onSearch={() => undefined}
      onOpen={() => undefined}
    />,
  );
  return { ...served, asked: () => asked };
}

/** The open chat's row in the list. */
export const row = async () =>
  within(await screen.findByRole("list", { name: "Chats" })).getByRole("button");
