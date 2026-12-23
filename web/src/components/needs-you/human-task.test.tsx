import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { HumanTaskCard } from "@/components/needs-you/human-task";
import { task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// An answer on the card settles the task's chat: while it holds a plan, which is then discarded, the card asks to
// confirm first (docs/spec/planning-sessions.md, An answer), a human task's card as any other.

const KEY = "gh:acme/app#5";

test("a human task's Done and Drop ask to confirm while its chat holds a plan", async () => {
  const sent: string[] = [];
  const answered = { ...task({ key: KEY }), state: "closed" as const };
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/release", ({ response }) => {
      sent.push("done");
      return response(200).json(answered);
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/drop", ({ response }) => {
      sent.push("drop");
      return response(200).json(answered);
    }),
  );
  renderWithRouter(
    <HumanTaskCard project="acme" taskKey={KEY} reason="Do it." holdsPlan chatButton={null} />,
  );
  const dialog = () => screen.findByRole("dialog", { name: "Discard the chat's plan?" });

  fireEvent.click(await screen.findByRole("button", { name: "Done" }));
  const done = await dialog();
  expect(sent).toEqual([]);
  fireEvent.click(within(done).getByRole("button", { name: "Done" }));
  await expect.poll(() => sent).toEqual(["done"]);
  await expect.poll(() => screen.queryByRole("dialog")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Drop" }));
  const form = await screen.findByRole("form", { name: "Drop task" });
  fireEvent.click(within(form).getByRole("button", { name: "Drop" }));
  const drop = await dialog();
  expect(sent).toEqual(["done"]);
  fireEvent.click(within(drop).getByRole("button", { name: "Drop" }));
  await expect.poll(() => sent).toEqual(["done", "drop"]);
});
