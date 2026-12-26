import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { NeedsYou } from "@/components/needs-you/needs-you";
import { needOf } from "@/components/needs-you/need";
import { GATE_NOTE_MAX } from "@/lib/gate-note";
import { notification } from "@/test/fixtures";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A run's question with options (docs/spec/asking-a-person.md, Question formats): its card lists them as a chat does,
// one click answers, and the field under them still takes an answer in the person's own words.

const OPTIONS = [
  { label: "Google first", meaning: "Most sign-ups use it.", recommended: true },
  { label: "GitLab first", meaning: "Two teams asked.", recommended: false },
];

function open(access: "write" | "read" = "write") {
  const sent: unknown[] = [];
  server.use(
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ request, response }) => {
      sent.push(await request.json());
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  const item = notification({ id: 1, human_need: "instruction", options: OPTIONS });
  renderWithRouter(asSignedIn(access, <NeedsYou need={needOf(item)} project="acme" />));
  return sent;
}

test("a click on an option answers with its label and line, and the recommended one is marked", async () => {
  const sent = open();
  const asks = within(await screen.findByRole("group", { name: "The agent asks" }));
  expect(asks.getAllByRole("button")).toHaveLength(2);
  expect(asks.getByRole("button", { name: /Google first recommended/ })).toBeInTheDocument();
  expect(asks.queryByRole("button", { name: /GitLab first recommended/ })).toBeNull();

  fireEvent.click(asks.getByRole("button", { name: /GitLab first/ }));

  await expect
    .poll(() => sent)
    .toEqual([{ decision: "approve", note: "GitLab first: Two teams asked." }]);
});

test("the option's number answers too, with what the field holds", async () => {
  const sent = open();
  const words = await screen.findByLabelText("Your answer");
  fireEvent.change(words, { target: { value: "Keep one session code." } });
  fireEvent.keyDown(words, { key: "1" }); // typing in the field picks nothing
  fireEvent.keyDown(document, { key: "2" });

  await expect
    .poll(() => sent)
    .toEqual([
      { decision: "approve", note: "GitLab first: Two teams asked.\nKeep one session code." },
    ]);
});

test("an option that is past the limit with what the field holds is off and says why; a shorter one answers", async () => {
  const sent = open();
  // room for "GitLab first: Two teams asked.\n" (31), not for "Google first: Most sign-ups use it.\n" (36)
  const words = "x".repeat(GATE_NOTE_MAX - 31);
  fireEvent.change(await screen.findByLabelText("Your answer"), { target: { value: words } });

  const asks = within(screen.getByRole("group", { name: "The agent asks" }));
  expect(asks.getByRole("button", { name: /Google first/ })).toBeDisabled();
  expect(asks.getByText(/shorten your answer/)).toBeInTheDocument();
  fireEvent.keyDown(document, { key: "1" });
  fireEvent.keyDown(document, { key: "2" });

  await expect
    .poll(() => sent)
    .toEqual([{ decision: "approve", note: `GitLab first: Two teams asked.\n${words}` }]);
});

test("an answer in the person's own words is sent as written", async () => {
  const sent = open();
  fireEvent.change(await screen.findByLabelText("Your answer"), { target: { value: "Neither" } });
  fireEvent.click(screen.getByRole("button", { name: "Answer" }));

  await expect.poll(() => sent).toEqual([{ decision: "approve", note: "Neither" }]);
});

test("a viewer reads the options and picks none", async () => {
  open("read");
  const asks = within(await screen.findByRole("group", { name: "The agent asks" }));
  for (const option of asks.getAllByRole("button")) expect(option).toBeDisabled();
});
