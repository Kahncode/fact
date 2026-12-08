import { fireEvent, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { OnboardingPage } from "@/routes/onboarding";
import { runDetail, step } from "@/test/fixtures";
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

test("once the run ended, Restart starts a new run of the same task in the factory project", async () => {
  serve();
  const started = vi.fn();
  server.use(
    http.post("/api/v1/runs", async ({ request, response }) => {
      started(await request.json());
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
    expect(started).toHaveBeenCalledWith(
      expect.objectContaining({ project: "_factory", task_key: KEY }),
    );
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
