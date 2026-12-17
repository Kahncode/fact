import { fireEvent, screen, within } from "@testing-library/react";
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

function serve(hasConfig = false) {
  server.use(
    http.get("/api/v1/github/repositories", ({ response }) => response(200).json(REACHABLE)),
    http.get("/api/v1/github/repositories/{owner}/{name}/config", ({ params, response }) =>
      response(200).json({ full_name: `${params.owner}/${params.name}`, has_config: hasConfig }),
    ),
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
  await screen.findByRole("radiogroup", { name: "Tasks" });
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

test("a home without .fact/ asks only Tasks and where its tasks run, and creating sends the ones chosen", async () => {
  serve();
  let sent: unknown;
  server.use(
    http.post("/api/v1/projects", async ({ request, response }) => {
      sent = await request.json();
      return response(422).json({
        detail: [{ loc: ["body", "name"], msg: "stop here", type: "value_error" }],
      });
    }),
  );
  renderWithQuery(<NewProject onRegistered={() => undefined} />);
  fireEvent.click(await screen.findByRole("radio", { name: "acme/home" }));

  const tasks = await screen.findByRole("radiogroup", { name: "Tasks" });
  expect(within(tasks).getByRole("radio", { name: /GitHub issues of acme\/home/ })).toBeChecked();
  const where = screen.getByRole("radiogroup", { name: "Where its tasks run" });
  expect(within(where).getByRole("radio", { name: /Docker on your machine/ })).toBeChecked();
  // the project extends fact's stock workflows: how it merges and which agent it runs are theirs
  expect(screen.queryByRole("radiogroup", { name: "Merging" })).not.toBeInTheDocument();
  expect(screen.queryByRole("radiogroup", { name: "Agent" })).not.toBeInTheDocument();

  fireEvent.click(within(tasks).getByRole("radio", { name: /fact's own tasks/ }));
  fireEvent.click(within(where).getByRole("radio", { name: /without a sandbox/ }));
  fireEvent.click(screen.getByRole("button", { name: "Create and onboard" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("stop here");
  expect(sent).toEqual({
    name: "home",
    home: "acme/home",
    choices: { task_source: "internal", runner_pool: "local" },
  });
});

test("a home with .fact/ says it is used as it is, and still asks where its tasks run", async () => {
  serve(true);
  renderWithQuery(<NewProject onRegistered={() => undefined} />);
  fireEvent.click(await screen.findByRole("radio", { name: "acme/home" }));

  expect(await screen.findByText(/already has a/)).toHaveTextContent(
    "acme/home already has a .fact/ folder. fact checks it and uses it as it is.",
  );
  expect(screen.queryByRole("radiogroup", { name: "Tasks" })).not.toBeInTheDocument();
  expect(screen.getByRole("radiogroup", { name: "Where its tasks run" })).toBeInTheDocument();
  expect(
    screen.getByText("You connect the machine while fact sets the project up."),
  ).toBeInTheDocument();
});

test("an empty list is told apart from a filter that matches nothing", async () => {
  serve();
  const { unmount } = renderWithQuery(<NewProject onRegistered={() => undefined} />);
  fireEvent.change(await screen.findByRole("searchbox", { name: "Filter repositories" }), {
    target: { value: "nothing" },
  });
  expect(screen.getByText(/No repository matches/)).toHaveTextContent("nothing");
  unmount();

  server.use(
    http.get("/api/v1/github/repositories", ({ response }) =>
      response(200).json({ ...REACHABLE, repositories: [] }),
    ),
  );
  renderWithQuery(<NewProject onRegistered={() => undefined} />);
  expect(await screen.findByRole("link", { name: "Install it on one" })).toHaveAttribute(
    "href",
    REACHABLE.install_url,
  );
  expect(screen.queryByRole("searchbox")).toBeNull();
});
