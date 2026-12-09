import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { EditPage } from "@/routes/edit";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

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
  task_key: "fact:_factory/edit-1",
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
        key: "fact:_factory/edit-1",
        run: { ...started, project: "_factory", temporal_url: "" },
        resumed: false,
      });
    }),
  );
  return calls;
}

async function tooltipOf(button: HTMLElement): Promise<string | null> {
  const target = button.closest<HTMLElement>("[tabindex='0']");
  if (!target) return null;
  fireEvent.focus(target);
  return (await screen.findByRole("tooltip")).textContent;
}

test("Open PR stays off, saying why, until the last fact-check passed; the panel shows the .fact/ diff", async () => {
  serve({ state: "running", key: "k", run_id: "r1" }, { ...WAITING, check_passed: false });
  renderWithRouter(<EditPage project="acme" message={undefined} onStarted={vi.fn()} />);

  const open = await screen.findByRole("button", { name: "Open PR" });
  expect(open).toBeDisabled();
  expect(await tooltipOf(open)).toBe("The last fact-check did not pass");
  expect(screen.getByLabelText(".fact/project.yaml")).toHaveTextContent('+fact: "~0.5"');
  expect(screen.queryByRole("button", { name: /^Tasks/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).not.toBeInTheDocument();
});

test("once fact-check passed, Open PR opens the PR", async () => {
  const calls = serve(
    { state: "running", key: "k", run_id: "r1" },
    { ...WAITING, check_passed: true, can_commit: true },
  );
  renderWithRouter(<EditPage project="acme" message={undefined} onStarted={vi.fn()} />);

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
    { state: "running", key: "k", run_id: "r1" },
    { ...WAITING, check_passed: true, can_commit: true },
  );
  server.use(
    http.post("/api/v1/runs/{run_id}/session/commit", ({ response }) =>
      response(422).json({
        detail: [{ loc: ["path", "run_id"], msg: "not a run", type: "value_error" }],
      }),
    ),
  );
  renderWithRouter(<EditPage project="acme" message={undefined} onStarted={vi.fn()} />);

  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Open PR" })).toBeEnabled();
  });
  fireEvent.click(screen.getByRole("button", { name: "Open PR" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The PR was not opened:");
});

test("once the PR is open the page links it, and Continue starts a new session on it", async () => {
  const done = runDetail({ ...RUN, status: "finished", outcome: "succeeded" });
  const calls = serve({ state: "open_pr", key: "k", run_id: "r1", pr: PR }, WAITING, done);
  renderWithRouter(<EditPage project="acme" message={undefined} onStarted={vi.fn()} />);

  expect(await screen.findByText("PR opened")).toBeInTheDocument();
  for (const link of screen.getAllByRole("link", { name: "PR #7" })) {
    expect(link).toHaveAttribute("href", PR.url);
  }
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await waitFor(() => {
    expect(calls).toEqual(['start ""']);
  });
});

test("a message from the address is prefilled and editable, and nothing starts before Send", async () => {
  const calls = serve({ state: "none" });
  const onStarted = vi.fn();
  renderWithRouter(
    <EditPage project="acme" message="Fix the import error" onStarted={onStarted} />,
  );

  const field = await screen.findByRole("textbox", { name: "Message" });
  expect(field).toHaveValue("Fix the import error");
  fireEvent.change(field, { target: { value: "Fix the import error in standard.py" } });
  expect(calls).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(onStarted).toHaveBeenCalled();
  });
  expect(calls).toEqual(['start "Fix the import error in standard.py"']);
});
