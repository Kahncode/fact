import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import { OpenInbox, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("answering a question from the side pane sends the answer, and the gate leaves the inbox", async () => {
  const posted = serve([
    notification({ id: 1, human_need: "instruction", created_at: new Date().toISOString() }),
  ]);
  renderWithRouter(<OpenInbox />);

  expect(await screen.findByRole("button", { name: "All 1" })).toBeInTheDocument();
  fireEvent.click(
    await within(await unresolvedList()).findByRole("button", { name: /Plan the login/ }),
  );
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  expect(within(pane).queryByRole("button", { name: /Approve|Reject/ })).toBeNull();
  fireEvent.change(within(pane).getByLabelText("Your answer"), { target: { value: "go ahead" } });
  fireEvent.click(within(pane).getByRole("button", { name: /Answer/ }));

  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(posted).toEqual([
    { path: "gate r1 needs_human-1", body: { decision: "approve", note: "go ahead" } },
  ]);
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
});

// FastAPI's answer to a request that does not validate: a list of problems, each with its field and limit.
const NOTE_TOO_LONG = {
  detail: [
    {
      loc: ["body", "note"],
      msg: "String should have at most 4000 characters",
      type: "string_too_long",
      ctx: { max_length: 4000 },
    },
  ],
};

test("a gate's answer the API refuses as not valid says which field and why", async () => {
  serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  server.use(
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", ({ response }) =>
      // the schema types `ctx` as empty: Pydantic fills it all the same
      response.untyped(HttpResponse.json(NOTE_TOO_LONG, { status: 422 })),
    ),
  );
  renderWithRouter(<OpenInbox />);

  fireEvent.click(
    await within(await unresolvedList()).findByRole("button", { name: /Plan the login/ }),
  );
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.click(within(pane).getByRole("button", { name: /Reject/ }));

  expect(await within(pane).findByText(/note: at most 4000 characters/)).toBeInTheDocument();
});

// A gate asking no need (onboarding's `review`, checks out of fixes) keeps Approve and Reject.
test("the keyboard opens the highlighted item and rejects a gate asking no need", async () => {
  const posted = serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  renderWithRouter(<OpenInbox />);
  await unresolvedList();

  fireEvent.keyDown(document, { key: "j" });
  fireEvent.keyDown(document, { key: "Enter" });
  await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.keyDown(document, { key: "x" });

  await expect
    .poll(() => posted)
    .toEqual([{ path: "gate r1 needs_human-1", body: { decision: "reject", note: "" } }]);
});

// An agent's action gate: the steps with a hand, Done (optional instructions) and Stop; `a` is Done, `x` opens Stop's
// form, which asks why as on the run's page.
test("an action gate is Done with its instructions, and the keyboard opens its Stop", async () => {
  const posted = serve([
    notification({
      id: 1,
      human_need: "action",
      body: "needs_human needs you to act: Add the deploy key.\n\nApprove or reject it in the inbox.",
      created_at: new Date().toISOString(),
    }),
  ]);
  server.use(
    http.post("/api/v1/runs/{run_id}/stop", async ({ params, request, response }) => {
      posted.push({ path: `stop ${params.run_id}`, body: await request.json() });
      return response(202).json({ run_id: params.run_id, human_touches: 1, hold_error: "" });
    }),
  );
  renderWithRouter(<OpenInbox item={1} />);
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  const card = within(pane).getByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent(/^Needs human action\. Do this, then choose Done\./);
  expect(card).toHaveTextContent("Add the deploy key.");
  expect(within(card).queryByRole("button", { name: /Approve|Reject/ })).toBeNull();
  fireEvent.keyDown(document, { key: "x" });
  const stop = await within(card).findByRole("form", { name: "Stop run" });
  fireEvent.change(within(stop).getByRole("textbox"), { target: { value: "not now" } });
  fireEvent.click(within(stop).getByRole("button", { name: "Stop run" }));
  await expect
    .poll(() => posted)
    .toEqual([{ path: "stop r1", body: { reason: "not now", force: false } }]);

  fireEvent.change(within(card).getByLabelText("Instructions (optional)"), {
    target: { value: " The key is in. " },
  });
  fireEvent.keyDown(document, { key: "a" });
  await expect
    .poll(() => posted.at(-1))
    .toEqual({
      path: "gate r1 needs_human-1",
      body: { decision: "approve", note: "The key is in." },
    });
});
