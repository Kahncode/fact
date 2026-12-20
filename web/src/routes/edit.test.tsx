import { useLocation, type HistoryState } from "@tanstack/react-router";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { EditChat } from "@/routes/edit";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const KEY = "fact:_factory/edit-1";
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
  saving: false,
  output: { title: "chore: raise the fact range", summary: "To 0.5." },
};
const PR = { repo: "acme/home", number: 7, url: "https://github.com/acme/home/pull/7" };
const OK = { run_id: "r1", human_touches: 1 };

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
        run: { ...started, project: "_factory" },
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

test("Open PR stays off, saying why, until the last fact-check passed; the panel shows the .fact/ diff", async () => {
  serve({ state: "running", key: KEY, run_id: "r1" }, { ...WAITING, check_passed: false });
  openChat();

  const open = await screen.findByRole("button", { name: "Open PR" });
  expect(open).toBeDisabled();
  expect(await tooltipOf(open)).toBe("The last fact-check did not pass");
  expect(screen.getByLabelText(".fact/project.yaml")).toHaveTextContent('+fact: "~0.5"');
  expect(screen.queryByRole("button", { name: /^Tasks/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).not.toBeInTheDocument();
});

test("once fact-check passed, Open PR opens the PR", async () => {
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

test("a refused Open PR says why", async () => {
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
  expect(await screen.findByRole("alert")).toHaveTextContent("The PR was not opened:");
});

test("once the PR is open the chat links it, and Continue starts a new session on it", async () => {
  const done = runDetail({ ...RUN, status: "finished", outcome: "succeeded" });
  const calls = serve({ state: "open_pr", key: KEY, run_id: "r1", pr: PR }, WAITING, done);
  openChat();

  expect(await screen.findByText("PR opened")).toBeInTheDocument();
  for (const link of screen.getAllByRole("link", { name: "PR #7" })) {
    expect(link).toHaveAttribute("href", PR.url);
  }
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await waitFor(() => {
    expect(calls).toEqual(['start ""']);
  });
});

test("a handed message is prefilled and editable, nothing starts before Send, which opens the edit's own chat", async () => {
  const calls = serve({ state: "none" });
  const router = openChat({ message: "Fix the import error" });

  const field = await screen.findByRole("textbox", { name: "Message" });
  expect(field).toHaveValue("Fix the import error");
  fireEvent.change(field, { target: { value: "Fix the import error in standard.py" } });
  expect(calls).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(router.state.location.pathname).toBe(CHATS + encodeURIComponent(KEY));
  });
  expect(router.state.location.state.message).toBeUndefined();
  expect(calls).toEqual(['start "Fix the import error in standard.py"']);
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
