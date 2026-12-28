import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import {
  COMPARISON,
  serveComparison,
  servePreview,
} from "@/components/improve/comparisons.fixtures";
import { ExperimentView } from "@/components/improve/experiment-page";
import { BENCH, EXPERIMENTS, PROJECT, TASKS } from "@/components/improve/improve.fixtures";
import { NewComparisonView } from "@/components/improve/new-comparison";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// New comparison (docs/spec/benchmarks.md, Comparisons): its numbers are the API's preview, a past task found in its
// search joins the benchmarks, and Compare and Compare again open it filled in.

const PAST = "gh:example/demo#5";
const on = (variant: string, pool: string) => ({ variant, pool: `${PROJECT}/${pool}` });
const values = (name: RegExp) =>
  screen.queryAllByRole<HTMLSelectElement>("combobox", { name }).map((select) => select.value);
const variants = () => values(/^Variant of setup/);

test("the total and Start follow the choices, and Start opens the comparison", async () => {
  serveComparison();
  servePreview();
  const started: Schemas["ComparisonAsk"][] = [];
  server.use(
    http.post("/api/v1/projects/{project}/comparisons", async ({ request, response }) => {
      started.push(await request.json());
      return response(201).json({ ...COMPARISON, id: 9 });
    }),
  );
  const { router } = renderWithRouter(<NewComparisonView project={PROJECT} />);

  const experiment = await screen.findByRole("combobox", { name: /Experiment/ });
  expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  expect(screen.queryByRole("option", { name: "session_labels" })).toBeNull(); // it has ended
  fireEvent.change(experiment, { target: { value: "verify_tool" } });
  expect(variants()).toEqual(["default", "tool"]);
  expect(screen.queryByRole("combobox", { name: /Runner pool/ })).toBeNull(); // the project has one
  fireEvent.click(screen.getByRole("checkbox", { name: "Retire the running label" }));
  expect(await screen.findByRole("button", { name: "Start 2 runs" })).toBeEnabled();
  expect(screen.getByRole("textbox", { name: /Runs each/ })).toHaveValue("3"); // the project's own

  fireEvent.change(screen.getByRole("textbox", { name: /Runs each/ }), { target: { value: "2" } });
  expect(await screen.findByRole("button", { name: "Compare" })).toBeEnabled(); // all done already
  fireEvent.click(screen.getByRole("checkbox", { name: "Rename the seeded runs" }));
  fireEvent.change(screen.getByRole("textbox", { name: /Runs each/ }), { target: { value: "4" } });
  fireEvent.click(await screen.findByRole("button", { name: "Start 8 runs" }));

  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/${PROJECT}/improve/comparisons/9`);
  expect(started).toEqual([
    {
      experiment: "verify_tool",
      setups: [on("default", "default"), on("tool", "default")],
      reference: 0,
      tasks: [BENCH, "fact:demo/bench-2"],
      runs_each: 4,
    },
  ]);
});

test("with several pools and no experiment, the default runs on each pool, and the person picks the reference", async () => {
  serveComparison(COMPARISON, ["studio", "cloud"]);
  const asked = servePreview();
  const started: Schemas["ComparisonAsk"][] = [];
  server.use(
    http.post("/api/v1/projects/{project}/comparisons", async ({ request, response }) => {
      started.push(await request.json());
      return response(201).json(COMPARISON);
    }),
  );
  renderWithRouter(<NewComparisonView project={PROJECT} />);

  expect(await screen.findByRole("combobox", { name: /Experiment/ })).toHaveValue("");
  expect(variants()).toEqual(["default", "default"]);
  expect(values(/^Runner pool/)).toEqual([`${PROJECT}/studio`, `${PROJECT}/cloud`]);
  expect(screen.getByRole("button", { name: "Add setup" })).toBeDisabled(); // every setup is there
  fireEvent.click(screen.getByRole("radio", { name: "Reference: setup 2" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Retire the running label" }));
  fireEvent.click(await screen.findByRole("button", { name: "Start 2 runs" }));

  await expect.poll(() => started).toHaveLength(1);
  expect(asked.at(-1)?.has("experiment")).toBe(false);
  expect(started[0]).toMatchObject({
    experiment: null,
    setups: [on("default", "studio"), on("default", "cloud")],
    reference: 1,
  });
});

test("choosing a past task adds it to the benchmarks and to the comparison", async () => {
  serveComparison();
  const asked = servePreview();
  const [benchmark] = TASKS;
  if (!benchmark) throw new Error("no task");
  const added = {
    ...benchmark,
    key: "fact:demo/bench-3",
    title: "Remember the tab",
    copied_from: PAST,
  };
  server.use(
    http.get("/api/v1/search", ({ response }) =>
      response(200).json({
        projects: [],
        runs: [],
        tasks: [
          {
            key: PAST,
            project: PROJECT,
            title: "Remember the tab",
            state: "closed",
            updated_at: null,
          },
        ],
      }),
    ),
    http.post("/api/v1/projects/{project}/benchmarks", async ({ request, response }) => {
      expect((await request.json()).task_key).toBe(PAST);
      server.use(
        http.get("/api/v1/projects/{project}/benchmarks", ({ response: again }) =>
          again(200).json([...TASKS, added]),
        ),
      );
      return response(201).json({ ...added, body: "", labels: [], base_sha: {} });
    }),
  );
  renderWithRouter(<NewComparisonView project={PROJECT} search={{ experiment: "verify_tool" }} />);

  fireEvent.change(await screen.findByRole("combobox", { name: "Another past task" }), {
    target: { value: "remember" },
  });
  fireEvent.click(await screen.findByRole("option", { name: /Remember the tab/ }));

  expect(await screen.findByRole("checkbox", { name: "Remember the tab" })).toBeChecked();
  await expect.poll(() => asked.at(-1)?.getAll("tasks")).toEqual(["fact:demo/bench-3"]);
});

test("Compare on an experiment's page opens the form with that experiment", async () => {
  serveComparison();
  const { router } = renderWithRouter(<ExperimentView project={PROJECT} name="verify_tool" />);

  fireEvent.click((await openMore()).getByRole("button", { name: "Compare" }));

  await expect
    .poll(() => router.state.location.href)
    .toBe(`/projects/${PROJECT}/improve/new-comparison?experiment=verify_tool`);
});

test("Compare again fills the form in as the comparison was", async () => {
  serveComparison();
  const asked = servePreview();
  renderWithRouter(<NewComparisonView project={PROJECT} search={{ from: 1 }} />);

  expect(await screen.findByRole("combobox", { name: /Experiment/ })).toHaveValue("verify_tool");
  await expect.poll(() => asked.at(-1)?.toString()).toContain("runs_each=6");
  expect(asked.at(-1)?.getAll("setups")).toEqual([
    `default@${PROJECT}/default`,
    `tool@${PROJECT}/default`,
  ]);
  expect(asked.at(-1)?.getAll("tasks")).toEqual(COMPARISON.tasks);
});

test("with no experiment declared and one pool, the form gives way to a note", async () => {
  serveComparison();
  server.use(
    http.get("/api/v1/projects/{project}/experiments", ({ response }) =>
      response(200).json(EXPERIMENTS.filter((experiment) => !experiment.declared)),
    ),
  );
  renderWithRouter(<NewComparisonView project={PROJECT} />);

  expect(await screen.findByText(/declares no experiment/)).toBeInTheDocument();
  expect(screen.queryByRole("form")).toBeNull();
});
