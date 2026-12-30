import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ChatsView } from "@/components/chats/chats-view";
import type { Chat } from "@/components/chats/model";
import { COMPLETE, KEY, RUN, serve, SESSION } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The open chat's row follows its header, whatever the list last read (docs/spec/ui-chats.md, The list).

/** Open the chat of `run` and `session`, which the list, read once, has in `state`; how often the list was asked. */
function open(session: Schemas["SessionStatus"], run: Schemas["RunDetail"], state: Chat["state"]) {
  serve(session, run);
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
  return () => asked;
}

const row = async () =>
  within(await screen.findByRole("list", { name: "Chats" })).getByRole("button");
const ENDED = { ...RUN, status: "finished" as const, outcome: "succeeded" as const };

test.each([
  ["its commit", { ...COMPLETE, state: "committing" as const }, RUN, "Committing the plan…"],
  ["its end", SESSION, ENDED, "Committed"],
])(
  "the open chat's row says %s as its header does, the list asked once",
  async (_what, session, run, words) => {
    const asked = open(session, run, "ready_to_commit");

    expect(await screen.findByText(words, { selector: "[role=status] *" })).toBeInTheDocument();
    await expect.poll(async () => (await row()).textContent).toContain(words);
    expect(await row()).not.toHaveTextContent("Ready to commit");
    expect(asked()).toBe(1);
  },
);

test("Your turn counts the open chat by its header", async () => {
  open({ ...SESSION, state: "thinking" }, RUN, "your_turn");

  expect(await screen.findByRole("button", { name: "Your turn 0" })).toBeInTheDocument();
  expect(await row()).toHaveTextContent("Answering…");
});

test.each(["thinking", "committing"] as const)(
  "a chat paused while %s says why in its row and its conversation, its header's chip Paused alone",
  async (state) => {
    open({ ...COMPLETE, state }, { ...RUN, paused: { cause: "no_runner" } }, "answering");

    const conversation = await screen.findByRole("region", { name: "Conversation" });
    expect(await within(conversation).findByText("No runner is connected")).toBeInTheDocument();
    expect(conversation).not.toHaveTextContent("Thinking");
    expect(await row()).toHaveTextContent(/Paused.*No runner is connected/);
    expect(screen.getByRole("status").textContent).toBe("Paused");
  },
);
