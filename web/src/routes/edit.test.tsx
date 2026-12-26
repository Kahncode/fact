import { useLocation, type HistoryState } from "@tanstack/react-router";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TASK } from "@/routes/plan.fixtures";
import { EditChat } from "@/routes/edit";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const KEY = "fact:acme/edit-1";
const DIFF = [
  "diff --git a/.fact/project.yaml b/.fact/project.yaml",
  "--- a/.fact/project.yaml",
  "+++ b/.fact/project.yaml",
  "@@ -1 +1 @@",
  '-fact: "~0.4"',
  '+fact: "~0.5"',
].join("\n");
const RUN = runDetail({
  id: "r1",
  task_key: KEY,
  workflow_type: "edit",
  trigger: "plan",
  status: "running",
  steps: [
    step({
      stage_id: "checkpoint",
      executor: "shell",
      status: "finished",
      outputs: {
        pushed: {},
        changes: [{ repo: "acme/home", path: ".fact/project.yaml", status: "M", diff: DIFF }],
      },
    }),
  ],
});
const WAITING: Schemas["SessionStatus"] = {
  stage_id: "edit",
  state: "waiting",
  turns: 1,
  reply: "",
  can_apply: false,
  plan_complete: false,
  can_commit: false,
  joins_turn: false,
  saving: false,
  output: { title: "chore: raise the fact range", summary: "To 0.5." },
};
const PR = {
  repo: "acme/home",
  number: 7,
  url: "https://github.com/acme/home/pull/7",
  state: "open" as const,
};
const OK = { run_id: "r1", human_touches: 1 };
/** The PR's title and body the agent wrote, stored as the run's `proposal` output. */
const DESCRIBED: Schemas["OutputOut"] = {
  output_type: "proposal",
  key: "proposal",
  data: { title: "chore: raise the fact range", body: "To 0.5." },
  pushed: true,
  state: null,
  url: null,
  created_at: "2026-11-29T08:10:00Z",
  updated_at: "2026-11-29T08:10:00Z",
};

/** Serve the project's edit and its run, the session `session`; record what the page posts. */
function serve(edit: Schemas["CurrentEdit"], session = WAITING, run = RUN) {
  const calls: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/edit", ({ response }) => response(200).json(edit)),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) => response(200).json(session)),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json([])),
    http.post("/api/v1/runs/{run_id}/session/commit", ({ response }) => {
      calls.push("open pr");
      return response(200).json(OK);
    }),
    http.post("/api/v1/projects/{project}/edit", async ({ request, response }) => {
      calls.push(`start "${(await request.json()).message}"`);
      const started = { run_id: "r2", workflow_id: "w", workflow_type: "edit" };
      return response(201).json({
        key: KEY,
        run: { ...started, project: "acme" },
        resumed: false,
      });
    }),
  );
  return calls;
}

const CHATS = "/projects/acme/chats/";

/** The chat of the address's key, as Chats opens it. */
function Opened() {
  const key = decodeURIComponent(useLocation().pathname.slice(CHATS.length));
  return <EditChat project="acme" chatKey={key} />;
}

/** Opens the project's AI edit, `chats/edit`, with what the navigation hands over. */
function openChat(state?: HistoryState) {
  return renderWithRouter(<Opened />, `${CHATS}edit`, state).router;
}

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
  expect(screen.queryByRole("button", { name: /Commit plan/ })).not.toBeInTheDocument();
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
  // the composer offers Send alone: no other way to start the agent
  const composer = screen.getByRole("form", { name: "Message the agent" });
  expect(
    within(composer)
      .getAllByRole("button")
      .map((b) => b.textContent),
  ).toEqual(["Send"]);
  fireEvent.change(within(composer).getByRole("textbox", { name: "Message" }), {
    target: { value: "Address the review" },
  });
  fireEvent.click(within(composer).getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(calls).toEqual(['start "Address the review"']);
  });
});

test("once its PR merged, the chat says so, links the PR and offers New AI edit alone", async () => {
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
  expect(screen.getByRole("button", { name: "New AI edit" })).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "Message" })).not.toBeInTheDocument();
});

test.each([
  ["not started", { state: "none" }],
  ["discarded", { state: "ended", key: KEY, run_id: "r1" }],
] as const)(
  "an AI edit %s holds its default message, and nothing starts before Send",
  async (_state, edit) => {
    const calls = serve(edit, WAITING, { ...RUN, status: "finished", outcome: "stopped" });
    const router = openChat();

    const field = await screen.findByRole("textbox", { name: "Message" });
    expect(field).toHaveValue("What is out of date in `.fact/`?");
    expect(calls).toEqual([]);
    fireEvent.change(field, { target: { value: "Move the range" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(calls).toEqual(['start "Move the range"']);
    });
    await expect.poll(() => router.state.location.pathname).toBe(CHATS + encodeURIComponent(KEY));
  },
);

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

test("a draft opens at its own chat, the handed message prefilled there", async () => {
  serve(
    { state: "draft", key: KEY, run_id: "r1" },
    WAITING,
    runDetail({ ...RUN, status: "finished", outcome: "stopped" }),
  );
  const router = openChat({ message: "Fix the import error" });

  await waitFor(() => {
    expect(router.state.location.pathname).toBe(CHATS + encodeURIComponent(KEY));
  });
  expect(await screen.findByRole("textbox", { name: "Message" })).toHaveValue(
    "Fix the import error",
  );
});
