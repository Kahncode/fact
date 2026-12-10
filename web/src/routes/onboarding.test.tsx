import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { OnboardingPage } from "@/routes/onboarding";
import { runDetail, step } from "@/test/fixtures";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const KEY = "fact:_factory/onboard-widgets";
const PR = {
  repo: "example/widgets",
  number: 3,
  url: "https://github.com/example/widgets/pull/3",
  state: "open",
  merge_review: null,
};

// The onboarding run, stopped at `detect` with its onboarding PR open.
const ENDED = runDetail({
  task_key: KEY,
  workflow_type: "onboard",
  status: "finished",
  outcome: "stopped",
  cost_usd: "1.25",
  prs: [PR],
  manifest: [
    { id: "detect", label: "Detect", executor: "github" },
    { id: "configure", label: "Configure", executor: "gate" },
  ],
  steps: [step({ stage_id: "detect", executor: "github", outcome: "stopped" })],
});

function serve() {
  server.use(
    http.get("/api/v1/projects/{project}/onboarding", ({ response }) =>
      response(200).json({
        project: "widgets",
        status: "onboarding",
        task: { key: KEY, title: "Onboard widgets", state: "open", labels: [] },
        run: ENDED,
      }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(ENDED)),
  );
}

test("the view shows the run's stages, its cost as the factory's and its links", async () => {
  serve();
  renderWithRouter(<OnboardingPage project="widgets" onAbandoned={() => undefined} />);

  expect(await screen.findByRole("listitem", { name: /^Detect: Current/ })).toHaveAttribute(
    "aria-current",
    "step",
  );
  expect(screen.getByRole("listitem", { name: /^Configure: To come/ })).toBeInTheDocument();
  expect(screen.getByText(/\$1\.25/).parentElement).toHaveTextContent("paid by the factory");
  expect(screen.getByRole("link", { name: /its page in _factory/ })).toHaveAttribute(
    "href",
    "/projects/_factory/runs/r1",
  );
  expect(screen.getByRole("link", { name: /example\/widgets#3/ })).toHaveAttribute("href", PR.url);
  expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument();
});

test("once the run ended, Restart starts a new run of the onboarding task", async () => {
  serve();
  const started = vi.fn();
  server.use(
    http.post("/api/v1/projects/{project}/onboarding/restart", ({ params, response }) => {
      started(params.project);
      return response(201).json({
        run_id: "r2",
        workflow_id: "run-2",
        workflow_type: "onboard",
        project: "_factory",
        temporal_url: "",
      });
    }),
  );
  renderWithRouter(<OnboardingPage project="widgets" onAbandoned={() => undefined} />);

  fireEvent.click(await screen.findByRole("button", { name: "Restart" }));

  await vi.waitFor(() => {
    expect(started).toHaveBeenCalledWith("widgets");
  });
});

test("Abandon offers to close the onboarding PR, then leaves the view", async () => {
  serve();
  const abandoned = vi.fn();
  const asked = vi.fn();
  server.use(
    http.post("/api/v1/projects/{project}/abandon", async ({ request, response }) => {
      asked(await request.json());
      return response(200).json({ task_key: KEY, closed_prs: [PR.url] });
    }),
  );
  renderWithRouter(<OnboardingPage project="widgets" onAbandoned={abandoned} />);

  fireEvent.click(await screen.findByRole("button", { name: "Abandon" }));
  const closePr = screen.getByRole("checkbox", { name: "Also close the onboarding PR on GitHub" });
  expect(closePr).toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "Abandon widgets" }));

  await vi.waitFor(() => {
    expect(abandoned).toHaveBeenCalled();
  });
  expect(asked).toHaveBeenCalledWith({ close_pr: true });
});

test("the setup stage's checklist shows as advice once recorded, and the run went on past it", async () => {
  const checks = [
    {
      id: "merge",
      title: "Merge method and auto-merge",
      status: "advice",
      message: "Turn on Allow auto-merge",
      link: "https://github.com/example/widgets/settings",
    },
  ];
  const run = runDetail({
    ...ENDED,
    manifest: [
      { id: "setup", label: "Repository setup", executor: "github" },
      { id: "review", label: "Review .fact/", executor: "gate" },
    ],
    steps: [
      step({
        id: "s1",
        stage_id: "setup",
        executor: "github",
        outputs: { repositories: [{ full_name: "example/widgets", home: true, checks }] },
      }),
      step({ id: "s2", stage_id: "review", executor: "gate", outcome: "stopped" }),
    ],
  });
  server.use(
    http.get("/api/v1/projects/{project}/onboarding", ({ response }) =>
      response(200).json({
        project: "widgets",
        status: "onboarding",
        task: { key: KEY, title: "Onboard widgets", state: "open", labels: [] },
        run,
      }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
  );
  renderWithRouter(<OnboardingPage project="widgets" onAbandoned={() => undefined} />);

  const advice = await screen.findByRole("region", { name: "Repository setup" });
  expect(advice).toHaveTextContent("Advice only");
  expect(screen.getByRole("listitem", { name: "Merge method and auto-merge" })).toHaveTextContent(
    "Turn on Allow auto-merge",
  );
  expect(screen.getByRole("listitem", { name: /^Review \.fact\/: Current/ })).toBeInTheDocument();
});

// The onboarding run at `scaffold`, its `connect` gate open beside it.
const CONNECTING = runDetail({
  task_key: KEY,
  workflow_type: "onboard",
  status: "running",
  outcome: null,
  manifest: [
    { id: "detect", label: "Detect the repository", executor: "github" },
    { id: "connect", label: "Connect a runner", executor: "gate" },
    { id: "scaffold", label: "Write the template", executor: "shell" },
    { id: "activate", label: "Activate the project", executor: "github" },
  ],
  steps: [
    step({ id: "s1", stage_id: "detect", executor: "github" }),
    step({
      id: "s2",
      stage_id: "connect",
      executor: "gate",
      status: "waiting",
      outcome: null,
      outputs: { gate_id: "connect-1" },
    }),
  ],
});

function serveConnecting(runnerPool: "docker" | "local", answered: string[] = []) {
  server.use(
    http.get("/api/v1/projects/{project}/onboarding", ({ response }) =>
      response(200).json({
        project: "widgets",
        status: "onboarding",
        task: { key: KEY, title: "Onboard widgets", state: "open", labels: [] },
        run: CONNECTING,
        choices: {
          task_source: "github",
          merging: "wait",
          harness: "codex",
          runner_pool: runnerPool,
        },
        connect_pool: "default",
      }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(CONNECTING)),
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json([])),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({ fact_version: "0.15.0", factory_sha: "3e1f9c2", open: [] }),
    ),
    http.post("/api/v1/pools/{project}/{pool}/tokens", async ({ params, request, response }) => {
      const { name } = await request.json();
      const record = {
        id: 1,
        pool: `${params.project}/${params.pool}`,
        name,
        created_at: "2026-12-10T10:00:00Z",
        last_used_at: null,
      };
      return response(201).json({ record, token: "fact_pool_abc" });
    }),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      const body = await request.json();
      answered.push(`${params.gate_id} ${body.decision}`);
      return response(200).json({ run_id: params.run_id, human_touches: 1 });
    }),
  );
}

test("while `connect` is open, Connect a runner shows beside the current stage, and Connect later answers it", async () => {
  const answered: string[] = [];
  serveConnecting("docker", answered);
  renderWithRouter(<OnboardingPage project="widgets" onAbandoned={() => undefined} />);

  expect(
    await screen.findByRole("listitem", { name: /^Write the template: Current/ }),
  ).toHaveAttribute("aria-current", "step");
  const stages = within(screen.getByRole("navigation", { name: "Onboarding stages" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);
  expect(stages).toEqual([
    "Detect the repository",
    "Write the template",
    "Connect a runner · meanwhile",
    "Activate the project",
  ]);
  const panel = await screen.findByRole("region", {
    name: "Connect a runner to widgets / default",
  });
  const command = await within(panel).findByLabelText("The command");
  expect(command.textContent).toContain("--pool widgets/default --token fact_pool_abc");
  expect(command.textContent).not.toContain("--type"); // Docker, the default
  expect(within(panel).getByLabelText("The secrets")).toHaveTextContent("CODEX_API_KEY=");
  expect(within(panel).getByRole("list", { name: "Requirements" })).toHaveTextContent("Docker");

  fireEvent.click(screen.getByRole("button", { name: "Connect later" }));

  await expect.poll(() => answered).toEqual(["connect-1 approve"]);
});

test("a project onboarded to run on the machine without a sandbox joins with `--type local`", async () => {
  serveConnecting("local");
  renderWithRouter(<OnboardingPage project="widgets" onAbandoned={() => undefined} />);

  const command = await screen.findByLabelText("The command");
  expect(command.textContent).toContain("--token fact_pool_abc --type local");
  expect(screen.getByRole("list", { name: "Requirements" })).not.toHaveTextContent("Docker");
});

test("a member sees the Connect step read-only: no token is made and Connect later is not offered", async () => {
  const made = vi.fn();
  serveConnecting("docker");
  server.use(
    http.post("/api/v1/pools/{project}/{pool}/tokens", ({ response }) => {
      made();
      return response(422).json({ detail: [] });
    }),
  );
  renderWithRouter(
    asSignedIn("write", <OnboardingPage project="widgets" onAbandoned={() => undefined} />),
  );

  expect(
    await screen.findByText("A project admin connects the runner from here."),
  ).toBeInTheDocument();
  expect(screen.queryByLabelText("The command")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Connect later" })).not.toBeInTheDocument();
  expect(made).not.toHaveBeenCalled();
});
