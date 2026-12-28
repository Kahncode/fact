import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RepositoriesSection } from "@/components/settings/repositories-section";
import { VIEWER_HINT } from "@/lib/access";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

function check(
  id: string,
  title: string,
  status: Schemas["SetupCheck"]["status"],
  message: string,
): Schemas["SetupCheck"] {
  return {
    id,
    title,
    status,
    message,
    link: `https://github.com/acme/home/settings#${id}`,
  } as Schemas["SetupCheck"];
}

function setup(labels: Schemas["SetupCheck"]["status"]): Schemas["ProjectRepositorySetup"] {
  return {
    repositories: [
      {
        full_name: "acme/home",
        home: true,
        task_repository: true,
        checks: [
          check("merge", "Merge method", "advice", "Turn on Allow squash merging"),
          check("labels", "fact's labels", labels, "Of fact's 18 labels, 18 missing"),
          check(
            "branch_rules",
            "Default branch rules",
            "unknown",
            "The GitHub App could not read it",
          ),
        ],
      },
      {
        full_name: "acme/lib",
        home: false,
        task_repository: false,
        checks: [
          {
            ...check("access", "GitHub App access", "advice", "The GitHub App is not installed"),
            link: "https://github.com/apps/fact/installations/new",
          },
          check("labels", "fact's labels", "passed", "Not the task repository"),
        ],
      },
    ],
  };
}

const REFUSED = "Confirming it needs admin on other/tools on GitHub, which ada does not have";

const PROJECT = {
  name: "acme",
  home_repo: "acme/home",
  repositories: [
    { full_name: "acme/home", role: "app", default_branch: "main", merge_order: 0 },
    { full_name: "acme/lib", role: "lib", default_branch: "main", merge_order: 1 },
  ],
  settings: { task_source: { type: "github", repo: "acme/home" } },
} as unknown as Schemas["ProjectDetail"];

/** acme/lib and other/tools wait for a confirmation when `waiting`; only the first is the viewer's to confirm. */
function serve(calls: string[], waiting = false) {
  let synced = false;
  let confirmed = false;
  server.use(
    http.get("/api/v1/projects/{project}/repository-setup", ({ response }) =>
      response(200).json(setup(synced ? "passed" : "advice")),
    ),
    http.post("/api/v1/projects/{project}/labels/sync", ({ response }) => {
      calls.push("sync");
      synced = true;
      return response(200).json({ repo: "acme/home", labels: [], changed: 18 });
    }),
    http.get("/api/v1/projects/{project}/repository-confirmations", ({ response }) => {
      const lib = { full_name: "acme/lib", role: "lib", can_confirm: true };
      const tools = {
        full_name: "other/tools",
        role: "tools",
        can_confirm: false,
        reason: REFUSED,
      };
      if (!waiting) return response(200).json({ waiting: [] });
      return response(200).json({ waiting: confirmed ? [tools] : [lib, tools] });
    }),
    http.post(
      "/api/v1/projects/{project}/repositories/{owner}/{name}/confirm",
      ({ params, response }) => {
        calls.push(`confirm ${params.owner}/${params.name}`);
        confirmed = true;
        return response(200).json({ full_name: "acme/lib", confirmed_by: "ada" });
      },
    ),
  );
}

test("a repository opens on the checks that did not pass, with their links, and Sync labels fixes the labels", async () => {
  const calls: string[] = [];
  serve(calls);
  renderWithRouter(
    asSignedIn("admin", <RepositoriesSection project={PROJECT} />),
    "/projects/acme/settings?tab=setup",
  );

  const home = await screen.findByRole("listitem", { name: "acme/home" });
  expect(await within(home).findByText("2 suggestions")).toBeInTheDocument();
  expect(home).toHaveTextContent("Home · app · tasks come from GitHub Issues here");
  expect(within(home).getByRole("group")).toHaveAttribute("open");
  const merge = within(home).getByRole("listitem", { name: "Merge method" });
  expect(merge).toHaveTextContent("Turn on Allow squash merging");
  expect(within(merge).getByRole("link", { name: /Open on GitHub/ })).toHaveAttribute(
    "href",
    "https://github.com/acme/home/settings#merge",
  );
  expect(within(home).getByRole("listitem", { name: "Default branch rules" })).toHaveTextContent(
    "Unknown",
  );
  const lib = screen.getByRole("listitem", { name: "acme/lib" });
  // the App's install link comes back to this page (lib/github-install.ts); every other link is GitHub's own
  const access = within(lib).getByRole("listitem", { name: "GitHub App access" });
  const install = new URL(
    within(access)
      .getByRole("link", { name: /Open on GitHub/ })
      .getAttribute("href") ?? "",
  );
  expect(install.searchParams.get("state")).toBe("/projects/acme/settings?tab=setup");
  expect(lib).toHaveTextContent("Passed: fact's labels");
  expect(within(lib).queryByRole("button", { name: "Sync labels" })).not.toBeInTheDocument();

  fireEvent.click(within(home).getByRole("button", { name: "Sync labels" }));

  expect(await within(home).findByText("1 suggestion")).toBeInTheDocument();
  expect(home).toHaveTextContent("Passed: fact's labels");
  expect(calls).toEqual(["sync"]);
});

test("a repository to confirm has Confirm, off with its reason for one the viewer may not confirm", async () => {
  const calls: string[] = [];
  serve(calls, true);
  renderWithRouter(asSignedIn("admin", <RepositoriesSection project={PROJECT} />));

  // named by the config alone, not yet one of the project's
  const tools = await screen.findByRole("listitem", { name: "other/tools" });
  expect(tools).toHaveTextContent("To confirm");
  expect(tools).toHaveTextContent(REFUSED);
  expect(within(tools).getByRole("button", { name: "Confirm" })).toBeDisabled();

  const lib = screen.getByRole("listitem", { name: "acme/lib" });
  fireEvent.click(within(lib).getByRole("button", { name: "Confirm" }));

  await waitFor(() => {
    expect(lib).not.toHaveTextContent("To confirm");
  });
  expect(tools).toHaveTextContent("To confirm");
  expect(calls).toEqual(["confirm acme/lib"]);
});

test("a read viewer sees Sync labels, disabled, saying why", async () => {
  serve([]);
  renderWithRouter(asSignedIn("read", <RepositoriesSection project={PROJECT} />));

  await expectReadOnly(await screen.findByRole("button", { name: "Sync labels" }), VIEWER_HINT);
});
