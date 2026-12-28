import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ExperimentView } from "@/components/improve/experiment-page";
import { EXPERIMENT, PROJECT, serveImprove } from "@/components/improve/improve.fixtures";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Run on a task, on an experiment's page (docs/spec/experiments.md, Run on a task): its form shows a refusal and opens
// the run once started, and the forced runs are listed apart from the arms.

const FORCED: Schemas["ForcedRun"][] = [
  {
    run_id: "r-going",
    task_key: "gh:example/demo#12",
    task_title: "Tidy the parser",
    variant: "tool",
    status: "running",
    outcome: null,
    cost_usd: 0.4,
    scores: {},
    reached: false,
    created_at: "2026-12-20T10:00:00Z",
  },
  {
    run_id: "r-docs",
    task_key: "gh:example/demo#13",
    variant: "tool",
    status: "finished",
    outcome: "succeeded",
    cost_usd: 1.25,
    scores: { code_quality: 0.8 },
    reached: false,
    created_at: "2026-12-19T10:00:00Z",
  },
];

test("Run on a task shows a refusal in its form, then opens the run it started", async () => {
  serveImprove(["studio", "cloud"]);
  const asked: unknown[] = [];
  server.use(
    http.post(
      "/api/v1/projects/{project}/experiments/{name}/runs",
      async ({ request, response }) => {
        const body = await request.json();
        asked.push(body);
        if (body.task_key.endsWith("#7"))
          return response.untyped(
            HttpResponse.json(
              { detail: { message: "gh:example/demo#7 has unfinished dependencies" } },
              { status: 409 },
            ),
          );
        return response(201).json({
          project: PROJECT,
          run_id: "r-new",
          workflow_id: "wf",
          workflow_type: "standard",
        });
      },
    ),
  );
  const { router } = renderWithRouter(<ExperimentView project={PROJECT} name="verify_tool" />);

  fireEvent.click((await openMore()).getByRole("button", { name: "Run on a task" }));
  const form = within(screen.getByRole("form", { name: "Run on a task" }));
  expect(form.getByText("This is a live run: it opens a PR and can merge it.")).toBeInTheDocument();
  expect(form.queryByRole("combobox", { name: "Variant" })).toBeNull(); // one variant: nothing to pick
  fireEvent.change(form.getByRole("combobox", { name: "Task" }), {
    target: { value: "gh:example/demo#7" },
  });
  fireEvent.click(form.getByRole("button", { name: "Start" }));

  expect(await form.findByRole("alert")).toHaveTextContent(
    "gh:example/demo#7 has unfinished dependencies",
  );
  fireEvent.change(form.getByRole("combobox", { name: "Task" }), {
    target: { value: " gh:example/demo#4 " },
  });
  fireEvent.change(form.getByRole("combobox", { name: "Runner pool" }), {
    target: { value: "demo/cloud" },
  });
  fireEvent.click(form.getByRole("button", { name: "Start" }));

  await expect.poll(() => router.state.location.pathname).toBe(`/projects/${PROJECT}/runs/r-new`);
  expect(asked).toEqual([
    { task_key: "gh:example/demo#7", variant: "tool", pool: null },
    { task_key: "gh:example/demo#4", variant: "tool", pool: "demo/cloud" },
  ]);
});

test("the forced runs are listed apart, each with its outcome, cost and scores, running ones included", async () => {
  serveImprove();
  server.use(
    http.get("/api/v1/projects/{project}/experiments/{name}", ({ response }) =>
      response(200).json({ ...EXPERIMENT, forced_runs: FORCED }),
    ),
  );
  renderWithRouter(<ExperimentView project={PROJECT} name="verify_tool" />);

  const table = within(await screen.findByRole("table", { name: "Forced runs" }));
  const [going, docs] = table
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row));
  expect(going?.getByText("Tidy the parser")).toBeInTheDocument();
  expect(going?.queryByText("Never reached the experiment's code")).toBeNull(); // still running
  expect(docs?.getByText("Never reached the experiment's code")).toBeInTheDocument();
  expect(docs?.getByText("$1.25")).toBeInTheDocument();
  expect(docs?.getByText("Code quality 0.8")).toBeInTheDocument();
});

test("with no forced run, the section is absent", async () => {
  serveImprove();
  renderWithRouter(<ExperimentView project={PROJECT} name="verify_tool" />);

  await screen.findByRole("table", { name: "By arm" });
  expect(screen.queryByRole("table", { name: "Forced runs" })).toBeNull();
});
