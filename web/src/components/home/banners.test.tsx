import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ProblemBanner } from "@/components/home/banners";
import { EDIT_KEY, serveEditStart } from "@/test/chat-start";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";
import { AGENTS, NO_TELEMETRY, projectProblem } from "@/test/fixtures";

// The project's one banner (docs/spec/project-problems.md, Project problems): its most severe problem, styled by
// its severity, its action for an admin alone.

const SHA = "a".repeat(40);

const ACME = {
  id: 1,
  name: "acme",
  home_repo: "example/acme",
  path: null,
  paused: false,
  status: "active",
  repositories: [],
  held: [],
  visibility: "private",
  access: "admin",
  open_runs: 0,
  quiet: false,
  first_sync_requested: false,
  starved: false,
} satisfies Schemas["ProjectOut"];

const REFUSED = projectProblem({
  case: "config_refused",
  severity: "error",
  title: "The worker refused `.fact/` of acme: no version of it runs until it is fixed.",
  detail: "ImportError: cannot import name 'gate'",
  reason: "",
  refusal: {
    class: "project",
    home_sha: SHA,
    file: ".fact/project.yaml",
    line: 3,
  },
});

const PAUSED = projectProblem({
  case: "project_paused",
  severity: "info",
  title: "acme is paused: fact starts nothing by itself.",
  open_runs: 0,
  open_chats: 0,
  detail: "",
  reason: "",
});

function serve(problems: Schemas["ProjectProblem"][]) {
  const resumed: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/problems", ({ response }) => response(200).json(problems)),
    http.get("/api/v1/projects/{project}", ({ response }) => response(200).json(ACME)),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.4.1",
        factory_sha: SHA,
        local_factory: false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
      }),
    ),
    http.post("/api/v1/projects/{project}/resume", ({ params, response }) => {
      resumed.push(params.project);
      return response(200).json({ ...ACME, paused: false });
    }),
  );
  return resumed;
}

test("an admin sees a refused config with no version running as an error banner with Fix with AI", async () => {
  serve([REFUSED, PAUSED]);
  const sent = serveEditStart();
  const { router } = renderWithRouter(asSignedIn("admin", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  // the most severe alone: the paused project is in the Inbox, not here
  expect(banner).toHaveTextContent("The worker refused .fact/ of acme: no version of it runs");
  expect(banner).not.toHaveTextContent("paused");
  expect(banner).toHaveAttribute("data-tone", "error");
  const fix = await within(banner).findByRole("button", { name: "Fix with AI" });
  await waitFor(() => {
    expect(fix).toBeEnabled();
  });
  fireEvent.click(fix);
  await waitFor(() => {
    expect(router.state.location.pathname).toBe(
      `/projects/acme/chats/${encodeURIComponent(EDIT_KEY)}`,
    );
  });
  expect(sent).toEqual([expect.stringContaining("ImportError: cannot import name 'gate'")]);
});

test("a member sees the same banner with no action", async () => {
  serve([REFUSED]);
  renderWithRouter(asSignedIn("write", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  expect(banner).toHaveTextContent("The worker refused .fact/ of acme");
  expect(within(banner).queryByRole("button")).not.toBeInTheDocument();
});

test("a refusal while an older version runs is a warning", async () => {
  serve([
    projectProblem({
      ...REFUSED,
      severity: "warning",
      title: "The worker refused the newest `.fact/` of acme.",
      headline: "The worker refused the newest `.fact/` of acme.",
    }),
  ]);
  renderWithRouter(asSignedIn("admin", <ProblemBanner project="acme" />));

  expect(await screen.findByRole("status")).toHaveAttribute("data-tone", "attention");
});

test("the paused banner is case 9: info, and an admin's Resume resumes the project", async () => {
  const resumed = serve([PAUSED]);
  renderWithRouter(asSignedIn("admin", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  expect(banner).toHaveTextContent(/^acme is paused: fact starts nothing by itself\.Resume$/);
  expect(banner).toHaveAttribute("data-tone", "neutral");
  fireEvent.click(within(banner).getByRole("button", { name: "Resume" }));
  await waitFor(() => {
    expect(resumed).toEqual(["acme"]);
  });
});

test.each([
  { runs: 1, chats: 0, says: "1 run still open.", links: ["/projects/acme/runs"] },
  { runs: 0, chats: 2, says: "2 chats still open.", links: ["/projects/acme/chats"] },
  {
    runs: 1,
    chats: 1,
    says: "1 run and 1 chat still open.",
    links: ["/projects/acme/runs", "/projects/acme/chats"],
  },
])("the paused banner links what is open: $says", async ({ runs, chats, says, links }) => {
  serve([{ ...PAUSED, open_runs: runs, open_chats: chats }]);
  renderWithRouter(asSignedIn("write", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  expect(banner).toHaveTextContent(`acme is paused: fact starts nothing by itself. ${says}`);
  const hrefs = within(banner)
    .getAllByRole("link")
    .map((link) => link.getAttribute("href"));
  expect(hrefs).toEqual(links);
});

test("a usage reserve's pause says its end from its own field, in the local time zone", async () => {
  const until = "2026-12-10T18:51:00+00:00";
  serve([
    projectProblem({
      case: "pool_reserve",
      severity: "warning",
      title:
        "Runner pool `docker` paused by its usage reserve until 2026-12-10 18:51 UTC: five_hour 90%",
      detail: "",
      pool: "acme/docker",
      paused_until: until,
      reason: "five_hour 90% (reserve 10%)",
    }),
  ]);
  renderWithRouter(asSignedIn("admin", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  const local = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
  expect(banner).toHaveTextContent(
    `Runner pool docker paused by its usage reserve until ${local.format(new Date(until))}: five_hour 90% (reserve 10%)`,
  );
  expect(banner).not.toHaveTextContent("UTC");
});

test("no runner connected leads an admin to connect one", async () => {
  serve([
    projectProblem({
      case: "no_runner",
      severity: "error",
      title: "No runner connected: nothing in this project runs until a machine joins its pool.",
      detail: "",
      reason: "",
    }),
  ]);
  renderWithRouter(asSignedIn("admin", <ProblemBanner project="acme" />));
  const banner = await screen.findByRole("status");
  expect(within(banner).getByRole("link", { name: "Connect a runner" })).toHaveAttribute(
    "href",
    "/projects/acme/settings#runners",
  );
});

test("a repository GitHub refuses links its Inbox item, for a member too", async () => {
  serve([
    projectProblem({
      case: "access_refused",
      severity: "error",
      title: "GitHub refuses fact a repository of acme: nothing in this project runs.",
      detail: "project acme: cannot read its home example/acme",
      notification_id: 7,
      error: "project acme: cannot read its home example/acme",
      reason: "",
    }),
  ]);
  renderWithRouter(asSignedIn("write", <ProblemBanner project="acme" />));
  const banner = await screen.findByRole("status");
  expect(banner).toHaveTextContent(
    "See the refusal: project acme: cannot read its home example/acme",
  );
  expect(within(banner).getByRole("link", { name: "See the refusal" })).toHaveAttribute(
    "href",
    "/projects/acme/inbox?item=7",
  );
});

test("a reached daily budget is a warning, and an admin's Lift for today lifts it", async () => {
  serve([
    projectProblem({
      case: "budget_reached",
      severity: "warning",
      title: "Daily budget of $10.00 reached ($10.40 spent today): no new task starts.",
      detail: "",
      reason: "",
      paused_until: "2026-12-18T00:00:00+00:00",
    }),
  ]);
  const lifted: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/budget/lift", ({ params, response }) => {
      lifted.push(params.project);
      return response(200).json(null);
    }),
  );
  renderWithRouter(asSignedIn("admin", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  expect(banner).toHaveAttribute("data-tone", "attention");
  fireEvent.click(within(banner).getByRole("button", { name: "Lift for today" }));
  await waitFor(() => {
    expect(lifted).toEqual(["acme"]);
  });
});
