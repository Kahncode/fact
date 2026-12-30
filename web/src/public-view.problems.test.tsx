import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { READ_ONLY_HINT, VIEWER_HINT } from "@/lib/access";
import { renderAt, serve } from "@/test/public-view";
import { projectProblem } from "@/test/fixtures";
import { expectReadOnly } from "@/test/read-only";
import { http, server } from "@/test/server";

// A public project's problems (docs/spec/project-problems.md, Project problems): for whoever may write it alone.

/** `demo` with no runner connected; returns the projects whose problems were asked for. */
function serveProblem() {
  const asked: string[] = [];
  const problem = projectProblem({
    case: "no_runner",
    severity: "error",
    title: "No runner connected",
  });
  server.use(
    http.get("/api/v1/projects/{project}/problems", ({ params, response }) => {
      asked.push(params.project);
      return response(200).json([problem]);
    }),
  );
  return asked;
}

test.each([
  ["anonymous", "Public view, read only."],
  ["viewer", "Read only."],
] as const)(
  "a project's problems are neither shown to the %s nor asked for",
  async (role, banner) => {
    serve(role);
    const asked = serveProblem();
    renderAt("/projects/demo/tasks");

    // the button that starts a chat reads the problems too, for whoever may start one
    const newTask = await screen.findByRole("button", { name: "New task" });
    expect(await screen.findByText(banner)).toBeInTheDocument();
    await expectReadOnly(newTask, role === "viewer" ? VIEWER_HINT : READ_ONLY_HINT);
    expect(screen.queryByText("No runner connected")).not.toBeInTheDocument();
    expect(asked).toEqual([]);
  },
);

test("a member sees the project's problem", async () => {
  serve("member");
  serveProblem();
  renderAt("/projects/demo/tasks");

  expect(await screen.findByText("No runner connected")).toBeInTheDocument();
});
