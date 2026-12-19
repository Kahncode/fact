import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { OnboardingPage } from "@/routes/onboarding";
import { asSignedIn } from "@/test/read-only";
import { NO_TELEMETRY, runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A new project's setup (docs/spec/onboarding.md, The page): its chat up to its PR's merge, then Connect a runner.

const KEY = "fact:_factory/edit-1";
const PR = {
  repo: "example/widgets",
  number: 3,
  url: "https://github.com/example/widgets/pull/3",
};
const RUN = runDetail({
  task_key: KEY,
  workflow_type: "onboard",
  trigger: "plan",
  status: "running",
  cost_usd: "1.25",
  steps: [
    step({
      stage_id: "checkpoint",
      executor: "shell",
      status: "finished",
      outputs: {
        pushed: {},
        changes: [
          { repo: PR.repo, path: ".fact/repo.yaml", status: "A", diff: "@@ -0,0 +1 @@\n+test: []" },
        ],
      },
    }),
  ],
});
const REPLY = "From your CI: **Test** is `npm test`.";
const READY: Schemas["SessionStatus"] = {
  stage_id: "talk",
  state: "waiting",
  turns: 1,
  reply: "",
  can_apply: false,
  plan_complete: false,
  can_commit: true,
  saving: false,
  check_passed: true,
};

interface Served {
  edit?: Schemas["CurrentEdit"];
  session?: Schemas["SessionStatus"];
  onboarding?: Partial<Schemas["Onboarding"]>;
}

/** Serve the setup; record what the page posts. */
function serve({
  edit = { state: "running", key: KEY, run_id: "r1" },
  session = READY,
  onboarding = {},
}: Served) {
  const calls: string[] = [];
  const run = edit.state === "running" ? RUN : { ...RUN, status: "finished" as const };
  server.use(
    http.get("/api/v1/projects/{project}/onboarding", ({ response }) =>
      response(200).json({ project: "widgets", status: "onboarding", ...onboarding }),
    ),
    http.get("/api/v1/projects/{project}/edit", ({ response }) => response(200).json(edit)),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) => response(200).json(session)),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) =>
      response(200).json([
        {
          id: 1,
          run_id: "r1",
          stage_id: "talk",
          author_type: "agent",
          author: "agent",
          source: "session",
          body: REPLY,
          at: "2026-12-17T10:00:00Z",
        },
      ]),
    ),
    http.post("/api/v1/runs/{run_id}/session/commit", ({ response }) => {
      calls.push("open pr");
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      calls.push(`say "${(await request.json()).text}"`);
      return response(200).json({ run_id: "r1", human_touches: 1, queued: false, replaced: false });
    }),
    http.post("/api/v1/projects/{project}/edit", async ({ request, response }) => {
      calls.push(`start "${(await request.json()).message}"`);
      return response(201).json({
        key: KEY,
        run: { run_id: "r2", workflow_id: "w", workflow_type: "onboard", project: "_factory" },
        resumed: false,
      });
    }),
  );
  return calls;
}

function open() {
  return renderWithRouter(
    <OnboardingPage project="widgets" onAbandoned={() => Promise.resolve()} />,
  );
}

test("the setup is a chat that names no stage, run or cost, and opens the PR", async () => {
  const calls = serve({});
  open();

  expect(await screen.findByText(/From your CI/)).toBeInTheDocument();
  expect(screen.getByText("Show the files fact writes")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/_factory|\$1\.25|checkpoint|transcript/i);
  expect(screen.queryByRole("region", { name: /Connect a runner/ })).not.toBeInTheDocument();

  fireEvent.click(await screen.findByRole("button", { name: "Open PR" }));
  await expect.poll(() => calls).toEqual(["open pr"]);
});

test("a config that fails fact's check holds the PR, and one click asks the agent to fix it", async () => {
  const calls = serve({ session: { ...READY, can_commit: false, check_passed: false } });
  open();

  fireEvent.click(await screen.findByRole("button", { name: "Ask the agent to fix it" }));

  expect(screen.getByRole("button", { name: "Open PR" })).toBeDisabled();
  await expect.poll(() => calls).toEqual(['say "Fix what the check found."']);
});

test("the open PR is linked to merge on GitHub, and a message changes it", async () => {
  const calls = serve({ edit: { state: "open_pr", key: KEY, run_id: "r1", pr: PR } });
  open();

  expect(await screen.findByRole("link", { name: /Review on GitHub/ })).toHaveAttribute(
    "href",
    PR.url,
  );
  expect(screen.getByText("Waiting for the PR to be merged")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Drop the lint step" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await expect.poll(() => calls).toEqual(['start "Drop the lint step"']);
});

test.each([
  ["its PR was closed", null, /is not set up/],
  ["the merged config is invalid", "unknown key: pool.", /unknown key: pool\./],
])("with no setup open since %s, it can be started again", async (_why, problem, says) => {
  const calls = serve({ edit: { state: "none" }, onboarding: { config_problem: problem } });
  open();

  expect(await screen.findByText(says)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Set it up" }));
  await expect.poll(() => calls).toEqual(['start ""']);
});

test("Abandon offers to close the PR, then leaves the page", async () => {
  serve({ edit: { state: "open_pr", key: KEY, run_id: "r1", pr: PR } });
  const closed: boolean[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/abandon", async ({ request, response }) => {
      closed.push((await request.json()).close_pr);
      return response(200).json({ task_key: KEY, closed_prs: [], pr_errors: [] });
    }),
  );
  const left = vi.fn(() => Promise.resolve());
  renderWithRouter(<OnboardingPage project="widgets" onAbandoned={left} />);

  await screen.findByRole("link", { name: /Review on GitHub/ });
  fireEvent.click(screen.getByRole("button", { name: "Abandon" }));
  expect(screen.getByRole("checkbox", { name: "Also close the PR on GitHub" })).toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "Abandon widgets" }));

  await vi.waitFor(() => {
    expect(left).toHaveBeenCalled();
  });
  expect(closed).toEqual([true]);
});

/** Serve the project live, its pool without a runner; record the pool tokens made. */
function serveLive() {
  serve({ onboarding: { status: "active" } });
  const made: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) =>
      response(200).json({
        id: 4,
        name: "widgets",
        home_repo: PR.repo,
        status: "active",
        paused: false,
        repositories: [],
        settings: { runner_pool: "default" },
      } as unknown as Schemas["ProjectDetail"]),
    ),
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json([])),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.27.0",
        factory_sha: "3e1f9c2",
        open: [],
        telemetry: NO_TELEMETRY,
      }),
    ),
    http.post("/api/v1/pools/{project}/{pool}/tokens", async ({ params, request, response }) => {
      const { name } = await request.json();
      made.push(params.pool);
      const record = {
        id: 1,
        pool: `${params.project}/${params.pool}`,
        name,
        created_at: "2026-12-10T10:00:00Z",
        last_used_at: null,
      };
      return response(201).json({ record, token: "fact_pool_abc" });
    }),
  );
  return made;
}

test("once live, the page offers Connect a runner, and Connect later opens the project", async () => {
  const made = serveLive();
  open();

  expect(await screen.findByRole("heading", { name: "widgets is live" })).toBeInTheDocument();
  const panel = await screen.findByRole("region", {
    name: "Connect a runner to widgets / default",
  });
  expect(await within(panel).findByLabelText("The command")).toHaveTextContent(
    "--pool widgets/default --token fact_pool_abc",
  );
  expect(made).toEqual(["default"]);
  expect(screen.getByRole("link", { name: "Connect later" })).toHaveAttribute(
    "href",
    "/projects/widgets",
  );
});

test("a member of a live project makes no token and is sent to the project", async () => {
  const made = serveLive();
  renderWithRouter(
    asSignedIn("write", <OnboardingPage project="widgets" onAbandoned={() => Promise.resolve()} />),
  );

  expect(await screen.findByRole("link", { name: "Open widgets" })).toBeInTheDocument();
  expect(screen.queryByLabelText("The command")).not.toBeInTheDocument();
  expect(made).toEqual([]);
});
