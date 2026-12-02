import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { NewProject } from "@/components/projects/new-project";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

const REACHABLE: Schemas["ReachableRepositories"] = {
  app_slug: "fact-factory",
  install_url: "https://github.com/apps/fact-factory/installations/new",
  error: null,
  repositories: [
    { full_name: "acme/home", project: null },
    { full_name: "acme/web", project: "web" },
    { full_name: "acme/_tools", project: null },
  ],
};

function serve() {
  server.use(
    http.get("/api/v1/github/repositories", ({ response }) => response(200).json(REACHABLE)),
  );
}

test("a home registered already cannot be picked", async () => {
  serve();
  renderWithQuery(<NewProject onRegistered={() => undefined} />);

  expect(await screen.findByRole("radio", { name: "acme/web" })).toBeDisabled();
});

test("creating shows the API's refusal", async () => {
  serve();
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

  expect(await screen.findByRole("textbox", { name: "Project name" })).toHaveValue("home");
  fireEvent.click(screen.getByRole("button", { name: "Create and onboard" }));

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Could not create the project: name: String should match pattern",
  );
});

test("the suggested name drops the leading underscores system names keep", async () => {
  serve();
  renderWithQuery(<NewProject onRegistered={() => undefined} />);
  fireEvent.click(await screen.findByRole("radio", { name: "acme/_tools" }));

  expect(await screen.findByRole("textbox", { name: "Project name" })).toHaveValue("tools");
});
