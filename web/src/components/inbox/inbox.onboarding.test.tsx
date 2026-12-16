import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { OpenInbox, serve } from "@/components/inbox/inbox.fixtures";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Onboarding's two gates in the Inbox (docs/spec/12-integrations.md, Onboarding a project), told apart by their
// `card`: review is Open PR, Request changes (a note needed) and Stop; connect is Connect a runner and Connect later.

const REVIEW = notification({
  id: 1,
  title: "fact:_factory/onboard-widgets waits for you at gate review-1 (review)",
  body: "Review the config fact wrote for this project. Nothing is on your default branch yet.",
  dedupe_key: "r1:gate:review-1",
  card: "review",
  subject: "widgets",
  approve_label: "Open PR",
  decline_label: "Request changes",
  created_at: new Date().toISOString(),
});

const CONNECT = notification({
  id: 2,
  title: "fact:_factory/onboard-widgets waits for you at gate connect-1 (connect)",
  body: "This project needs a machine to run its tasks.",
  dedupe_key: "r1:gate:connect-1",
  card: "connect",
  subject: "widgets",
  created_at: new Date().toISOString(),
});

async function openCard() {
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  return within(pane).getByRole("region", { name: "Needs you" });
}

test("the review gate asks a note for Request changes, opens Stop on x and opens the PR on a", async () => {
  const posted = serve([REVIEW]);
  server.use(
    http.post("/api/v1/runs/{run_id}/stop", async ({ params, request, response }) => {
      posted.push({ path: `stop ${params.run_id}`, body: await request.json() });
      return response(202).json({ run_id: params.run_id, human_touches: 1, hold_error: "" });
    }),
  );
  renderWithRouter(<OpenInbox item={1} />);
  const card = await openCard();

  expect(card.textContent).not.toMatch(/approve|reject|decline/i);
  const changes = within(card).getByRole("button", { name: "Request changes" });
  expect(changes).toBeDisabled();
  expect(within(card).getByRole("button", { name: /Open PR/ })).toBeEnabled();

  fireEvent.keyDown(document, { key: "x" });
  const stop = await within(card).findByRole("form", { name: "Stop run" });
  fireEvent.change(within(stop).getByRole("textbox"), { target: { value: "wrong repo" } });
  fireEvent.click(within(stop).getByRole("button", { name: "Stop run" }));
  await expect
    .poll(() => posted)
    .toEqual([{ path: "stop r1", body: { reason: "wrong repo", force: false } }]);

  fireEvent.change(within(card).getByLabelText("What should change?"), {
    target: { value: " lint is npm run lint " },
  });
  fireEvent.click(changes);
  await expect
    .poll(() => posted.at(-1))
    .toEqual({
      path: "gate r1 review-1",
      body: { decision: "reject", note: "lint is npm run lint" },
    });
});

test("the review gate's a approves it", async () => {
  const posted = serve([REVIEW]);
  renderWithRouter(<OpenInbox item={1} />);
  await openCard();

  fireEvent.keyDown(document, { key: "a" });
  await expect
    .poll(() => posted)
    .toEqual([{ path: "gate r1 review-1", body: { decision: "approve", note: "" } }]);
});

test("the connect gate links to the onboarding view, answers with Connect later, and x does nothing", async () => {
  const posted = serve([CONNECT]);
  const { router } = renderWithRouter(<OpenInbox item={2} />);
  const card = await openCard();

  expect(card.textContent).not.toMatch(/approve|reject|decline/i);
  expect(within(card).queryByRole("textbox")).toBeNull();
  expect(within(card).getByRole("link", { name: /Connect a runner/ })).toHaveAttribute(
    "href",
    "/projects/widgets/onboarding",
  );
  fireEvent.keyDown(document, { key: "x" });
  fireEvent.keyDown(document, { key: "a" });
  await expect.poll(() => router.state.location.pathname).toBe("/projects/widgets/onboarding");
  expect(posted).toEqual([]);

  fireEvent.click(within(card).getByRole("button", { name: "Connect later" }));
  await expect
    .poll(() => posted)
    .toEqual([{ path: "gate r1 connect-1", body: { decision: "approve", note: "" } }]);
});
