import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { OpenInbox, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { lookOf, NOTIFICATION_TYPE_FILTERS } from "@/components/inbox/model";
import { TASK } from "@/routes/plan.fixtures";
import { chatOver } from "@/test/chat-over";
import { serveSessionStart } from "@/test/chat-start";
import { notification } from "@/test/fixtures";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// What a workflow tells (docs/spec/ui-inbox.md, What a workflow tells): its look, its formatted body, its chat.

const MESSAGE = "Go through these tasks: gh:Kahncode/fact#31.";
const CHAT = "fact:demo/plan-7";

const notice = (fields: Partial<Schemas["NotificationOut"]> = {}) =>
  notification({
    id: 5,
    notification_type: "step_notice",
    informs: true,
    gate_id: null,
    severity: "info",
    title: "Report: 1 task to review",
    body: "One finding is **worth** a task.\n\n- gh:Kahncode/fact#31 One retry helper",
    chat: { label: "Plan this task", message: MESSAGE },
    dedupe_key: "r1:notice:1",
    created_at: new Date().toISOString(),
    ...fields,
  });

test("its icon is the one its workflow named, else its severity's, and its tint always its severity's", () => {
  const plain = {
    info: lookOf(notice()),
    warning: lookOf(notice({ severity: "warning" })),
    error: lookOf(notice({ severity: "error" })),
  };

  for (const severity of ["info", "warning", "error"] as const) {
    expect(plain[severity].icon).toBe(NOTIFICATION_TYPE_FILTERS[severity].icon);
    const named = lookOf(notice({ severity, icon: "pull_request" }));
    expect(named).toEqual({ ...plain[severity], icon: "pr" });
  }
  expect(new Set(Object.values(plain).map((look) => look.tone)).size).toBe(3);
  expect(lookOf(notice({ icon: "gone" }))).toEqual(plain.info); // a name fact no longer has
});

test("its body is formatted and its button starts a planning chat with its message, once read too", async () => {
  const told = notice();
  serve([told]);
  const sent = serveSessionStart(CHAT);
  server.use(
    http.post("/api/v1/notifications/{notification_id}/read", ({ response }) => {
      Object.assign(told, { resolved_at: "2026-11-29T10:00:00Z" }); // the API resolves it as it is read
      return response(200).json({ ...told });
    }),
  );
  renderWithRouter(asSignedIn("write", <OpenInbox item={5} />));

  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument(); // read, it left the list
  const pane = screen.getByRole("complementary", { name: "Inbox item" });
  expect((await within(pane).findByText("worth")).tagName).toBe("STRONG");
  expect(within(pane).getByRole("link", { name: "gh:Kahncode/fact#31" })).toHaveAttribute(
    "href",
    `/projects/demo/tasks/${encodeURIComponent("gh:Kahncode/fact#31")}`,
  );
  fireEvent.click(await within(pane).findByRole("button", { name: "Plan this task" }));

  await expect.poll(chatOver).toBe(`/projects/demo/chats/${encodeURIComponent(CHAT)}`);
  expect(sent).toEqual([MESSAGE]);
});

test("read, it stays open while the rest of the inbox is still read again", async () => {
  const told = notice();
  serve([told]);
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  let resolved = false;
  server.use(
    http.get("/api/v1/problems-to-fix", async ({ response }) => {
      if (resolved) await held; // read again after the item, it answers last
      return response(200).json([]);
    }),
    http.post("/api/v1/notifications/{notification_id}/read", ({ response }) => {
      resolved = true;
      Object.assign(told, { resolved_at: "2026-11-29T10:00:00Z" });
      return response(200).json({ ...told });
    }),
  );
  renderWithRouter(asSignedIn("write", <OpenInbox item={5} home />));

  await screen.findByText("Nothing in your inbox"); // it left the list
  expect(screen.getByRole("complementary", { name: "Inbox item" })).toBeInTheDocument();
  release();
});

test("pressed again, its button opens the chat already open with its message, sending nothing", async () => {
  serve([notice()]);
  const sent = serveSessionStart("fact:demo/plan-8");
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) =>
      response(200).json([
        {
          key: CHAT,
          title: MESSAGE,
          workflow: "plan",
          project: "demo",
          run_id: "p7",
          state: "answering",
          unread: false,
          last_at: "2026-11-29T08:00:00Z",
          last_author_type: "person",
          last_message: "",
        },
      ]),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ params, response }) =>
      response(200).json({ ...TASK, key: params.key, body: MESSAGE }),
    ),
  );
  renderWithRouter(asSignedIn("write", <OpenInbox item={5} />));

  await unresolvedList();
  fireEvent.click(await screen.findByRole("button", { name: "Plan this task" }));

  await expect.poll(chatOver).toBe(`/projects/demo/chats/${encodeURIComponent(CHAT)}`);
  expect(sent).toEqual([]);
});
