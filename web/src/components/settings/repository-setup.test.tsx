import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RepositorySetupSections } from "@/components/settings/repository-setup";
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
          check("merge", "Merge method and auto-merge", "advice", "Turn on Allow auto-merge"),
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

function serve(calls: string[]) {
  let synced = false;
  server.use(
    http.get("/api/v1/projects/{project}/repository-setup", ({ response }) =>
      response(200).json(setup(synced ? "passed" : "advice")),
    ),
    http.post("/api/v1/projects/{project}/labels/sync", ({ response }) => {
      calls.push("sync");
      synced = true;
      return response(200).json({ repo: "acme/home", labels: [], changed: 18 });
    }),
  );
}

test("each repository has its section, each check its status, message and link, and Sync labels fixes the labels", async () => {
  const calls: string[] = [];
  serve(calls);
  renderWithRouter(
    asSignedIn("admin", <RepositorySetupSections project="acme" />),
    "/projects/acme/settings?tab=setup",
  );

  const home = await screen.findByRole("region", { name: "Repository setup · acme/home" });
  const merge = within(home).getByRole("listitem", { name: "Merge method and auto-merge" });
  expect(merge).toHaveTextContent("Advice");
  expect(merge).toHaveTextContent("Turn on Allow auto-merge");
  expect(within(merge).getByRole("link", { name: /Open on GitHub/ })).toHaveAttribute(
    "href",
    "https://github.com/acme/home/settings#merge",
  );
  expect(within(home).getByRole("listitem", { name: "Default branch rules" })).toHaveTextContent(
    "Unknown",
  );
  const lib = screen.getByRole("region", { name: "Repository setup · acme/lib" });
  // the App's install link comes back to this page (lib/github-install.ts); every other link is GitHub's own
  const access = within(lib).getByRole("listitem", { name: "GitHub App access" });
  const install = new URL(
    within(access)
      .getByRole("link", { name: /Open on GitHub/ })
      .getAttribute("href") ?? "",
  );
  expect(install.searchParams.get("state")).toBe("/projects/acme/settings?tab=setup");
  expect(within(lib).queryByRole("button", { name: "Sync labels" })).not.toBeInTheDocument();

  const labels = within(home).getByRole("listitem", { name: "fact's labels" });
  fireEvent.click(within(labels).getByRole("button", { name: "Sync labels" }));

  expect(await within(labels).findByText("Passed")).toBeInTheDocument();
  expect(calls).toEqual(["sync"]);
});

test("a read viewer sees Sync labels, disabled, saying why", async () => {
  serve([]);
  renderWithRouter(asSignedIn("read", <RepositorySetupSections project="acme" />));

  await expectReadOnly(await screen.findByRole("button", { name: "Sync labels" }), VIEWER_HINT);
});
