import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { Conversation } from "@/components/plan/conversation";
import { PlanningChat } from "@/routes/plan";
import { KEY, RUN, SESSION, TASK, serve } from "@/routes/plan.fixtures";
import { asReader } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Who a person's message is headed by (docs/spec/ui-chats.md, Planning view): You for the person reading, from the
// moment it is sent, the username of whoever wrote it otherwise. `serve` signs `ada` in.

const said = (id: number, author: string, body: string): Schemas["MessageOut"] => ({
  id,
  run_id: "r1",
  stage_id: "plan",
  author_type: "person",
  author,
  source: "session",
  questions: [],
  answers: [],
  key: `m${String(id)}`,
  files: [],
  files_deleted: false,
  body,
  at: `2026-11-29T08:0${String(id)}:00Z`,
});

const headOf = (body: string) => screen.getByText(body).closest("li")?.firstElementChild;

test("one's own messages are headed You while sending, queued and recorded, another's by their username", async () => {
  const queued = { text: "And the gadget", author: "ada", at: "2026-11-29T08:06:00Z" };
  serve({ ...SESSION, state: "thinking", queued });
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, body: "Export the items", body_author: "grace" }),
    ),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) =>
      response(200).json([said(1, "ada", "As CSV"), said(2, "grace", "And as JSON")]),
    ),
    http.untyped.post("/api/v1/runs/:runId/session/messages", () => new Promise<never>(() => null)),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  await screen.findByText("As CSV");
  await expect.poll(() => headOf("As CSV")?.textContent).toBe("You");
  expect(headOf("And as JSON")).toHaveTextContent(/^grace$/);
  expect(headOf("Export the items")).toHaveTextContent(/^grace$/); // the chat's first message, its task's body
  expect(headOf("And the gadget")).toHaveTextContent(/^You· Queued$/);

  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Rather the widget" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(headOf("Rather the widget")).toHaveTextContent(/^You· Sending$/);
});

test("a signed-out visitor sees usernames only", async () => {
  renderWithRouter(
    asReader(
      <Conversation
        project="acme"
        run={RUN}
        session={{
          ...SESSION,
          state: "thinking",
          queued: { text: "And the gadget", author: "grace", at: "2026-11-29T08:06:00Z" },
        }}
        messages={[said(1, "ada", "As CSV")]}
        opening={{ body: "Export the items", author: "ada" }}
      />,
    ),
  );

  await screen.findByText("As CSV");
  expect(headOf("Export the items")).toHaveTextContent(/^ada$/);
  expect(headOf("As CSV")).toHaveTextContent(/^ada$/);
  expect(headOf("And the gadget")).toHaveTextContent(/^grace· Queued$/);
  expect(screen.queryByText("You")).not.toBeInTheDocument();
});
