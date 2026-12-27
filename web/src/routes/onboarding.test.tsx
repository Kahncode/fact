import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { setupPrompt } from "@/components/onboarding/setup-prompt";
import { OnboardingPage } from "@/routes/onboarding";
import { asSignedIn } from "@/test/read-only";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A new project's onboarding (docs/spec/onboarding.md, What the page shows): a checklist that ticks itself, the prompt
// for the person's agent while its `.fact/project.yaml` does not read, then Connect a runner.

const HOME = "example/widgets";
const ONBOARDING: Schemas["Onboarding"] = {
  project: "widgets",
  status: "onboarding",
  home: HOME,
  default_branch: "main",
  task_source: "github",
  runner_pool: "default",
  fact_version: "0.28.0",
  docs_url: "https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/",
  docs_pages: [],
  check_command:
    "uvx --python 3.15 --from 'fact-sdk @ git+https://github.com/Kahncode/fact@abc#subdirectory=sdk' fact-check .fact",
  webhooks: true,
  starter_files: [{ path: ".fact/project.yaml", content: "name: widgets\n" }],
};

/** Serve the onboarding, `checked` once Check again read the home; record the checks the page asks. */
function serve(
  onboarding: Partial<Schemas["Onboarding"]> = {},
  checked: Partial<Schemas["Onboarding"]> = {},
) {
  const calls: string[] = [];
  const now = () => ({ ...ONBOARDING, ...onboarding, ...(calls.length > 0 ? checked : {}) });
  server.use(
    http.get("/api/v1/projects/{project}/onboarding", ({ response }) => response(200).json(now())),
    http.post("/api/v1/projects/{project}/onboarding/check", ({ response }) => {
      calls.push("check");
      return response(200).json(now());
    }),
  );
  return calls;
}

function open() {
  return renderWithRouter(
    <OnboardingPage project="widgets" onAbandoned={() => Promise.resolve()} />,
  );
}

test("the page gives the prompt for the person's agent, and Copy prompt copies it whole", async () => {
  const writeText = vi.fn(() => Promise.resolve());
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  serve();
  open();

  fireEvent.click(await screen.findByRole("button", { name: "Copy prompt" }));

  expect(writeText).toHaveBeenCalledWith(setupPrompt(ONBOARDING));
  expect(screen.getByLabelText("The prompt")).toHaveTextContent("fact-check .fact");
  expect(screen.getByText(/Waiting for/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Check again" })).not.toBeInTheDocument(); // a push tells the page
  const page = document.body.textContent.replace(
    screen.getByLabelText("The prompt").textContent,
    "",
  );
  expect(page).not.toMatch(/\bruns?\b|stage|cost/i); // nothing of fact's insides
});

test("a pushed config that does not read says what is wrong, and the prompt fixes it", async () => {
  serve({ config_problem: "unknown key: pool." });
  open();

  expect(await screen.findByRole("alert")).toHaveTextContent("unknown key: pool.");
  expect(screen.getByLabelText("The prompt")).toHaveTextContent(
    /What fact says: ```text unknown key: pool\. ```/,
  );
});

test("a home fact could not read says so, keeps the setup prompt and offers Check again", async () => {
  serve({ access_problem: "cannot read .fact/project.yaml of example/widgets: 502" });
  open();

  expect(await screen.findByRole("alert")).toHaveTextContent("example/widgets: 502");
  expect(screen.getByLabelText("The prompt")).toHaveTextContent("You are setting up fact");
  expect(screen.getByRole("button", { name: "Check again" })).toBeInTheDocument();
});

test("without webhooks, Check again reads the home and moves the page on once it reads", async () => {
  const calls = serve({ webhooks: false }, { status: "active" });
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) =>
      response(200).json({
        id: 4,
        name: "widgets",
        home_repo: HOME,
        status: "active",
        paused: false,
        repositories: [],
        settings: null,
      } as unknown as Schemas["ProjectDetail"]),
    ),
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json([])),
  );
  open();

  fireEvent.click(await screen.findByRole("button", { name: "Check again" }));

  expect(await screen.findByRole("heading", { name: "widgets is live" })).toBeInTheDocument();
  expect(calls).toEqual(["check"]);
});

/** Serve the project live, its pool without a runner; record the pool tokens made. */
function serveLive() {
  serve({ status: "active" });
  const made: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) =>
      response(200).json({
        id: 4,
        name: "widgets",
        home_repo: HOME,
        status: "active",
        paused: false,
        repositories: [],
        settings: { pools: [{ name: "default", priority: 0 }] },
      } as unknown as Schemas["ProjectDetail"]),
    ),
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json([])),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.28.0",
        factory_sha: "3e1f9c2",
        local_factory: false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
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
  expect(screen.queryByRole("button", { name: "Copy prompt" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Abandon" })).not.toBeInTheDocument();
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
