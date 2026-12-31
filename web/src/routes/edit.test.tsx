import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { TASK } from "@/routes/plan.fixtures";
import {
  CHATS,
  DESCRIBED,
  KEY,
  openChat,
  Opened,
  PR,
  RUN,
  serve,
  WAITING,
} from "@/routes/edit.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

async function tooltipOf(button: HTMLElement): Promise<string | null> {
  const target = button.closest<HTMLElement>("[tabindex='0']");
  if (!target) return null;
  fireEvent.focus(target);
  return (await screen.findByRole("tooltip")).textContent;
}

test("Open PR stays off, saying why, until .fact/ passes its checks; the panel shows the .fact/ diff", async () => {
  serve({ state: "running", key: KEY, run_id: "r1" }, { ...WAITING, check_passed: false });
  openChat();

  const open = await screen.findByRole("button", { name: "Open PR" });
  expect(open).toBeDisabled();
  expect(await tooltipOf(open)).toBe(".fact/ does not pass its checks yet");
  expect(screen.getByLabelText(".fact/project.yaml")).toHaveTextContent('+fact: "~0.5"');
  expect(screen.queryByRole("button", { name: /^Tasks/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Commit / })).not.toBeInTheDocument();
});

test("what the agent asks shows on the composer, and Open PR waits for the answer", async () => {
  const questions = [{ text: "Which merges deploy?", several: false, options: [] }];
  serve(
    { state: "running", key: KEY, run_id: "r1" },
    { ...WAITING, check_passed: true, questions },
  );
  openChat();

  const card = await screen.findByRole("group", { name: "The agent asks" });
  expect(card).toHaveTextContent("Which merges deploy?");
  expect(await tooltipOf(screen.getByRole("button", { name: "Open PR" }))).toMatch(/answer it/);
});

test("once .fact/ passes its checks, Open PR opens the PR", async () => {
  const calls = serve(
    { state: "running", key: KEY, run_id: "r1" },
    { ...WAITING, check_passed: true, can_commit: true },
  );
  openChat();

  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Open PR" })).toBeEnabled();
  });
  fireEvent.click(screen.getByRole("button", { name: "Open PR" }));
  await waitFor(() => {
    expect(calls).toEqual(["open pr"]);
  });
});

test("a refused Open PR says so in the conversation, with Try again", async () => {
  serve(
    { state: "running", key: KEY, run_id: "r1" },
    { ...WAITING, check_passed: true, can_commit: true },
  );
  server.use(
    http.post("/api/v1/runs/{run_id}/session/commit", ({ response }) =>
      response(422).json({
        detail: [{ loc: ["path", "run_id"], msg: "not a run", type: "value_error" }],
      }),
    ),
  );
  openChat();

  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Open PR" })).toBeEnabled();
  });
  fireEvent.click(screen.getByRole("button", { name: "Open PR" }));
  const row = await screen.findByRole("listitem", { name: "The PR was not opened" });
  expect(within(row).getByRole("button", { name: "Try again" })).toBeInTheDocument();
});

test("with its PR open, the chat ends with its card, Review PR its main action, and Send changes the PR", async () => {
  const done = runDetail({
    ...RUN,
    status: "finished",
    outcome: "succeeded",
    outputs: [DESCRIBED],
  });
  const calls = serve({ state: "open_pr", key: KEY, run_id: "r1", pr: PR }, WAITING, done);
  openChat();

  const card = await screen.findByRole("listitem", { name: "PR #7" });
  expect(card).toHaveTextContent("chore: raise the fact range");
  expect(card).toHaveTextContent("Open");
  const review = within(card).getByRole("link", { name: "Review PR" });
  expect(review).toHaveAttribute("href", PR.url);
  expect(review).toHaveAttribute("target", "_blank");
  expect(screen.getByRole("status")).toHaveTextContent("In review");
  // the composer only attaches and sends: no other way to start the agent
  const composer = screen.getByRole("form", { name: "Message the agent" });
  expect(
    within(composer)
      .getAllByRole("button")
      .map((b) => b.ariaLabel ?? b.textContent),
  ).toEqual(["Attach files", "Send"]);
  fireEvent.change(within(composer).getByRole("textbox", { name: "Message" }), {
    target: { value: "Address the review" },
  });
  fireEvent.click(within(composer).getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(calls).toEqual(['start "Address the review"']);
  });
});

test("once its PR merged, the chat says so, links the PR and takes a follow-up", async () => {
  const done = runDetail({
    ...RUN,
    status: "finished",
    outcome: "succeeded",
    outputs: [DESCRIBED],
  });
  const merged = { ...PR, state: "merged" as const };
  serve({ state: "ended", key: KEY, run_id: "r1", pr: merged }, WAITING, done);
  renderWithRouter(<Opened />, CHATS + encodeURIComponent(KEY));

  const card = await screen.findByRole("listitem", { name: "PR #7" });
  expect(within(card).getByRole("link", { name: "View PR" })).toHaveAttribute("href", PR.url);
  expect(screen.getByRole("status")).toHaveTextContent("Merged");
  expect(screen.getByPlaceholderText("Ask for a follow-up…")).toBeEnabled();
});

test("its PR merged after a later message ended as a draft, the chat still says Merged", async () => {
  const stopped = runDetail({ ...RUN, status: "finished", outcome: "stopped" });
  const merged = { ...PR, state: "merged" as const };
  serve({ state: "ended", key: KEY, run_id: "r1", pr: merged }, WAITING, stopped);
  renderWithRouter(<Opened />, CHATS + encodeURIComponent(KEY));

  await screen.findByRole("listitem", { name: "PR #7" });
  expect(screen.getByRole("status")).toHaveTextContent("Merged");
});

test("an edit's conversation starts with the message that started it", async () => {
  serve({ state: "running", key: KEY, run_id: "r1" });
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key: KEY, body: "Fix this error." }),
    ),
  );
  openChat();

  expect(await screen.findByText("Fix this error.")).toBeVisible();
});
