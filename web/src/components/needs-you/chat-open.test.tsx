import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A forgotten chat keeps a ready task from starting (`chat_open`): Open chat goes back to it, and Discard chat, once
// confirmed, discards its draft so the task can start (docs/spec/ui-inbox.md, Needs you card).

const KEY = "gh:Kahncode/fact#512";

test("A forgotten chat's card opens the chat, and Discard chat discards its draft once confirmed", async () => {
  const discarded: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/discard", ({ params, response }) => {
      discarded.push(params.key);
      return response(200).json({ run_id: "p1", cancelled: false, deleted_branches: [] });
    }),
  );
  const item = notification({
    notification_type: "chat_open",
    run_id: "p1",
    task_key: KEY,
    title: "A chat on Export runs keeps it from starting",
    dedupe_key: `chat_open:${KEY}:9`,
  });
  renderWithRouter(<NeedsYou need={needOf(item)} project="fact" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(within(card).getByRole("link", { name: "Open chat" })).toHaveAttribute(
    "href",
    `/projects/fact/chats/${encodeURIComponent(KEY)}`,
  );
  fireEvent.click(within(card).getByRole("button", { name: "Discard chat" }));
  expect(discarded).toEqual([]); // it asks first
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Discard draft" }),
  );

  await expect.poll(() => discarded).toEqual([KEY]);
});
