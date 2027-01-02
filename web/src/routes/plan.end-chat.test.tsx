import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { NARROW_QUERY } from "@/lib/narrow";
import { PlanningChat } from "@/routes/plan";
import { KEY, PROPOSAL, QUESTIONS, RUN, SESSION, output, serve } from "@/routes/plan.fixtures";
import { stubMedia } from "@/test/media";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// End chat (docs/spec/planning-sessions.md, End chat): when a chat with nothing to write ends, and what it is after.

const NOTHING = { create: [], edit: [], close: [] };
const OFFER = { ...NOTHING, end_chat: true };
const GOING: Schemas["RunDetail"] = { ...RUN, steps: [] }; // its work branch changes no file
const ANSWERED: Schemas["SessionStatus"] = { ...SESSION, output: NOTHING };

function over(data: Record<string, unknown>, state: string | null = null): Schemas["RunDetail"] {
  return {
    ...GOING,
    status: "finished",
    outcome: "stopped",
    started_at: "2026-11-29T08:00:01Z",
    outputs: [{ ...output("proposal", data), state }],
  };
}

const open = () => renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

test.each([
  ["a going chat", false, { ...ANSWERED, output: OFFER }, GOING],
  ["a going chat, on a phone", true, { ...ANSWERED, output: OFFER }, GOING],
  ["a draft", false, ANSWERED, over(OFFER)],
])(
  "End chat, offered, is the main button and ends %s in one click",
  async (_, phone, live, run) => {
    if (phone) stubMedia(NARROW_QUERY);
    const { calls } = serve(live, run);
    open();

    const main = await screen.findByRole("button", { name: "End chat" });
    expect(main).toHaveClass("bg-primary");
    expect(screen.getByRole("button", { name: "Send" })).not.toHaveClass("bg-primary");
    expect(screen.queryByRole("button", { name: /^Commit / })).not.toBeInTheDocument();
    fireEvent.click(main);

    await waitFor(() => {
      expect(calls).toEqual(["end"]);
    });
  },
);

test.each([
  ["a going chat", ANSWERED, GOING],
  ["a draft", ANSWERED, over(NOTHING)],
])("with nothing offered, End chat is in ⋯ alone: %s", async (_, live, run) => {
  const { calls } = serve(live, run);
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/end", ({ response }) => {
      calls.push("end");
      return response.untyped(Response.json({ detail: "The agent is working" }, { status: 409 }));
    }),
  );
  open();

  await screen.findByText(/Archived items too/);
  await waitFor(async () => {
    expect((await openMore()).getByRole("button", { name: "End chat" })).toBeEnabled();
  });
  const rows = within(screen.getByRole("dialog", { name: "More actions" }));
  const names = rows.getAllByRole("button").map((row) => row.textContent);
  expect(names.indexOf("End chat")).toBe(names.length - 2); // right before Discard
  fireEvent.click(rows.getByRole("button", { name: "End chat" }));

  expect(await screen.findByText(/The agent is working/)).toBeInTheDocument();
  expect(calls).toEqual(["end"]);
});

test.each<[string, Schemas["SessionStatus"], Schemas["RunDetail"]]>([
  ["works", { ...ANSWERED, output: OFFER, state: "thinking" }, GOING],
  ["holds a plan", { ...SESSION, output: { ...PROPOSAL, end_chat: true } }, GOING],
  ["holds an answer", { ...ANSWERED, output: { ...OFFER, answer: { action: "done" } } }, GOING],
  ["holds a PR", { ...ANSWERED, output: { ...OFFER, fact_pr: { title: "a", body: "" } } }, GOING],
  ["holds a changed file", { ...ANSWERED, output: OFFER }, RUN],
  [
    "holds a file changed before it was resumed",
    { ...ANSWERED, output: OFFER },
    { ...GOING, changed_file: "spec/app.md" },
  ],
])("there is no End chat while the chat %s", async (_, live, run) => {
  serve(live, run);
  open();

  await screen.findByText(/Archived items too/);
  await screen.findByText(/^2 turns/);
  const more = await openMore();
  expect(more.getByRole("button", { name: "Discard" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End chat" })).not.toBeInTheDocument();
});

test("a question open leaves End chat in ⋯, never the main button", async () => {
  serve({ ...ANSWERED, output: OFFER, questions: QUESTIONS.slice(0, 1) }, GOING);
  open();

  await screen.findByText("Export archived items too?");
  expect((await openMore()).getByRole("button", { name: "End chat" })).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "End chat" })).toHaveLength(1);
});

test("an ended chat says Ended and takes a follow-up, as after a commit", async () => {
  serve(ANSWERED, over(OFFER, "ended"));
  open();

  expect(await screen.findByText("Ended", { selector: "span" })).toBeInTheDocument();
  expect(screen.getByPlaceholderText("Ask for a follow-up…")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "New chat" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "More actions" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End chat" })).not.toBeInTheDocument();
});
