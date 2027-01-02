import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ProblemBanner } from "@/components/home/banners";
import { chatOver } from "@/test/chat-over";
import { serveSessionStart } from "@/test/chat-start";
import { projectProblem } from "@/test/fixtures";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A project with several problems (docs/spec/project-problems.md, The banner): the most severe on one line, "+2 more"
// opening the others, each with its own action; what a line names is a link.

const COMMIT = "https://github.com/example/acme/commit/85c997c";

const PROBLEMS = [
  projectProblem({
    case: "pool_misconfigured",
    severity: "error",
    title: "Runner pool `docker` paused by an error in a workflow's code",
    headline: "Workflow code error stops pool `docker`",
    file: { text: ".fact/workflows/standard.py, line 41", url: "https://github.com/f#L41" },
    error: "TypeError: unexpected keyword argument 'level'",
    pool: "acme/docker",
  }),
  projectProblem({
    case: "default_branch_red",
    severity: "warning",
    title: "example/acme: main is red",
    headline: "`main` is red in example/acme",
    checks: [
      { text: "test", url: "https://ci/1" },
      { text: "lint", url: "https://ci/2" },
    ],
    commit: { text: "85c997c", url: COMMIT },
    detail: "- test: https://ci/1\n- lint: https://ci/2",
  }),
  projectProblem({
    case: "budget_reached",
    severity: "warning",
    title: "Daily budget of $40.00 reached.",
  }),
];

function serve(problems: Schemas["ProjectProblem"][]) {
  server.use(
    http.get("/api/v1/projects/{project}/problems", ({ response }) => response(200).json(problems)),
  );
}

test("+2 more opens the other problems, each with its links and its action", async () => {
  serve(PROBLEMS);
  const sent = serveSessionStart("fact:acme/plan-7");
  renderWithRouter(asSignedIn("admin", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  expect(banner).toHaveTextContent(
    "Workflow code error stops pool docker: .fact/workflows/standard.py, line 41: TypeError",
  );
  expect(banner).not.toHaveTextContent("is red");
  const more = within(banner).getByRole("button", { name: "+2 more" });
  expect(more).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(more);

  expect(banner).toHaveTextContent("main is red in example/acme: test and lint failed on 85c997c");
  expect(banner).toHaveTextContent("Daily budget of $40.00 reached.");
  expect(within(banner).getByRole("link", { name: "lint" })).toHaveAttribute(
    "href",
    "https://ci/2",
  );
  expect(within(banner).getByRole("link", { name: "85c997c" })).toHaveAttribute("href", COMMIT);
  expect(within(banner).getByRole("button", { name: "Lift for today" })).toBeInTheDocument();

  fireEvent.click(within(banner).getByRole("button", { name: "Fix with AI" }));
  await waitFor(() => {
    expect(chatOver()).toBe("/projects/acme/chats/fact%3Aacme%2Fplan-7");
  });
  expect(sent).toEqual([expect.stringContaining("- lint: https://ci/2")]);
});

test("a member who is not an admin reads the same lines with Fix with AI alone", async () => {
  serve(PROBLEMS);
  renderWithRouter(asSignedIn("write", <ProblemBanner project="acme" />));

  const banner = await screen.findByRole("status");
  fireEvent.click(within(banner).getByRole("button", { name: "+2 more" }));

  expect(banner).toHaveTextContent("Daily budget of $40.00 reached.");
  expect(within(banner).queryByRole("button", { name: "Lift for today" })).toBeNull();
  expect(within(banner).getByRole("button", { name: "Fix with AI" })).toBeInTheDocument();
});
