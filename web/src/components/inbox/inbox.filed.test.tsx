import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { OpenInbox, serveFiled } from "@/components/inbox/inbox.fixtures";
import { servePlanStart } from "@/test/chat-start";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";

test("a filed idea's item has Drop, whose form drops the task with no note", async () => {
  const dropped = serveFiled({ state: "idea", labels: ["fact:idea"], queue: "not_ready" });
  renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.click(await within(pane).findByRole("button", { name: "Drop" }));
  const form = within(pane).getByRole("form", { name: "Drop task" });
  fireEvent.click(within(form).getByRole("button", { name: "Drop" }));

  await expect.poll(() => dropped).toEqual([["gh:Kahncode/fact#30", { note: "", chat: false }]]);
});

test("a filed planned task's item has Plan, which starts its chat", async () => {
  serveFiled({ state: "planned", labels: ["fact:planned"], queue: "not_ready" });
  const sent = servePlanStart();
  const { router } = renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.click(await within(pane).findByRole("button", { name: "Plan" }));

  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/demo/chats/${encodeURIComponent("gh:Kahncode/fact#30")}`);
  expect(sent).toEqual(["Plan this task."]);
});

test("a reader sees a filed idea's Plan and Drop disabled", async () => {
  serveFiled({ state: "idea", labels: ["fact:idea"], queue: "not_ready" });
  renderWithRouter(asReader(<OpenInbox item={4} />));

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  await expectReadOnly(await within(pane).findByRole("button", { name: "Plan" }));
  await expectReadOnly(within(pane).getByRole("button", { name: "Drop" }));
});

test("a filed task already ready offers neither Plan nor Drop", async () => {
  serveFiled({ state: "ready", labels: ["fact:ready"], queue: "next" });
  renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  await within(pane).findByRole("region", { name: "Description" });
  await waitFor(() => {
    expect(within(pane).queryByText("Loading its runs…")).toBeNull(); // the task as its tracker has it now
  });
  expect(within(pane).queryByRole("button", { name: "Drop" })).toBeNull();
  expect(within(pane).queryByRole("button", { name: "Plan" })).toBeNull();
});
