import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { NewProject } from "@/components/projects/new-project";
import { GITHUB_APP_DOCS, PROJECT_CONFIG_DOCS } from "@/lib/docs";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

const INSTALL_URL = "https://github.com/apps/fact-factory/installations/new";

const REACHABLE: Schemas["ReachableRepositories"] = {
  app_slug: "fact-factory",
  install_url: INSTALL_URL,
  error: null,
  repositories: [
    { full_name: "acme/home", project: null },
    { full_name: "acme/web", project: "web" },
  ],
};

function check(fields: Partial<Schemas["HomeCheck"]>): Schemas["HomeCheck"] {
  return {
    home: "acme/home",
    ok: false,
    access_error: null,
    config_error: null,
    name: null,
    repositories: [],
    project: null,
    ...fields,
  };
}

function serve(answer: Schemas["HomeCheck"]) {
  server.use(
    http.get("/api/v1/github/repositories", ({ response }) => response(200).json(REACHABLE)),
    http.post("/api/v1/projects/check", ({ response }) => response(200).json(answer)),
  );
}

async function pick(fullName: string) {
  renderWithQuery(<NewProject onRegistered={() => undefined} />);
  fireEvent.click(await screen.findByRole("radio", { name: fullName }));
  return screen.findByRole("alert");
}

test("a home the GitHub App cannot read shows the API's error, how to install the App and the docs", async () => {
  serve(
    check({ access_error: "the GitHub App cannot reach acme/home: install it on the repository" }),
  );

  const alert = await pick("acme/home");

  expect(alert).toHaveTextContent("The GitHub App cannot read acme/home");
  expect(alert).toHaveTextContent(
    "the GitHub App cannot reach acme/home: install it on the repository",
  );
  const links = within(alert);
  expect(links.getByRole("link", { name: "Install the GitHub App" })).toHaveAttribute(
    "href",
    INSTALL_URL,
  );
  expect(links.getByRole("link", { name: "How to set up the GitHub App" })).toHaveAttribute(
    "href",
    GITHUB_APP_DOCS,
  );
  expect(screen.queryByRole("button", { name: "Register project" })).not.toBeInTheDocument();
});

test("a home without a valid .fact/project.yaml shows the API's error and the docs", async () => {
  serve(check({ config_error: "acme/home: .fact/project.yaml is invalid: name: field required" }));

  const alert = await pick("acme/home");

  expect(alert).toHaveTextContent("acme/home has no usable .fact/project.yaml");
  expect(alert).toHaveTextContent(".fact/project.yaml is invalid: name: field required");
  expect(
    within(alert).getByRole("link", { name: "How to write .fact/project.yaml" }),
  ).toHaveAttribute("href", PROJECT_CONFIG_DOCS);
  expect(screen.queryByRole("button", { name: "Register project" })).not.toBeInTheDocument();
});

test("a home registered already cannot be picked", async () => {
  serve(check({}));
  renderWithQuery(<NewProject onRegistered={() => undefined} />);

  expect(await screen.findByRole("radio", { name: "acme/web" })).toBeDisabled();
});

test("registering shows the API's refusal", async () => {
  serve(check({ ok: true, name: "acme", repositories: ["acme/home"] }));
  server.use(
    http.post("/api/v1/projects", ({ response }) =>
      response(422).json({
        detail: [
          {
            loc: ["body", "name"],
            msg: "String should match pattern",
            type: "string_pattern_mismatch",
          },
        ],
      }),
    ),
  );
  renderWithQuery(<NewProject onRegistered={() => undefined} />);
  fireEvent.click(await screen.findByRole("radio", { name: "acme/home" }));

  expect(await screen.findByRole("textbox", { name: "Project name" })).toHaveValue("acme");
  fireEvent.click(screen.getByRole("button", { name: "Register project" }));

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Could not register it: name: String should match pattern",
  );
});
