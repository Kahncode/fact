import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { openInList, row } from "@/components/chats/chats-view.fixtures";
import { COMPLETE, RUN, SESSION } from "@/routes/plan.fixtures";

// The open chat's row follows its header, whatever the list last read (docs/spec/ui-chats.md, The list).

const ENDED = { ...RUN, status: "finished" as const, outcome: "succeeded" as const };

test.each([
  ["its commit", { ...COMPLETE, state: "committing" as const }, RUN, "Committing the plan…"],
  ["its end", SESSION, ENDED, "Committed"],
])(
  "the open chat's row says %s as its header does, the list asked once",
  async (_what, session, run, words) => {
    const { asked } = openInList(session, run, "ready_to_commit");

    expect(await screen.findByText(words, { selector: "[role=status] *" })).toBeInTheDocument();
    await expect.poll(async () => (await row()).textContent).toContain(words);
    expect(await row()).not.toHaveTextContent("Ready to commit");
    expect(asked()).toBe(1);
  },
);

test("Your turn counts the open chat by its header", async () => {
  openInList({ ...SESSION, state: "thinking" }, RUN, "your_turn");

  expect(await screen.findByRole("button", { name: "Your turn 0" })).toBeInTheDocument();
  expect(await row()).toHaveTextContent("Answering…");
});

test.each(["thinking", "committing"] as const)(
  "a chat paused while %s says why in its row and its conversation, its header's chip Paused alone",
  async (state) => {
    openInList({ ...COMPLETE, state }, { ...RUN, paused: { cause: "no_runner" } }, "answering");

    const conversation = await screen.findByRole("region", { name: "Conversation" });
    expect(await within(conversation).findByText("No runner is connected")).toBeInTheDocument();
    expect(conversation).not.toHaveTextContent("Thinking");
    expect(await row()).toHaveTextContent(/Paused.*No runner is connected/);
    expect(screen.getByRole("status").textContent).toBe("Paused");
  },
);
