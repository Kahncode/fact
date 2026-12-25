import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { BenchmarkTaskView } from "@/components/improve/benchmark-task";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import {
  BENCH,
  benchRun,
  point,
  PROJECT,
  serveImprove,
  TASK,
} from "@/components/improve/improve.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Improve's benchmarks (docs/spec/benchmarks.md, The Benchmarks view): the list and a benchmark task's page.

function rowOf(table: string, name: string) {
  const found = within(screen.getByRole("table", { name: table }))
    .getAllByRole("row")
    .find((row) => within(row).queryAllByText(name).length > 0);
  if (!found) throw new Error(`no row ${name}`);
  return within(found);
}

test("Benchmarks says where each task stands, how its latest runs went and what still runs", async () => {
  serveImprove();
  server.use(
    http.get("/api/v1/projects/{project}/benchmarks/fill", ({ response }) =>
      response(200).json({
        id: 1,
        triggers: ["config", "run"],
        started_at: "2026-12-20T10:00:00Z",
        tasks: 2,
        runs_ended: 1,
        runs: 6,
      }),
    ),
  );
  renderWithRouter(<BenchmarksView project={PROJECT} />);

  await screen.findByRole("table", { name: "Benchmark tasks" });
  const copied = rowOf("Benchmark tasks", "Retire the running label");
  expect(copied.getByRole("link", { name: "#1" })).toBeInTheDocument();
  expect(copied.getByText("Up to date")).toBeInTheDocument();
  expect(copied.getAllByRole("link", { name: /^Run \d: Succeeded$/ })).toHaveLength(3);
  expect(copied.getByText("−10%")).toBeInTheDocument(); // $3.20 to $2.88
  expect(
    copied.getByRole("img", {
      name: "Cost of Retire the running label, oldest first: $4.00, $3.20, $2.88",
    }),
  ).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "Code quality" })).toBeInTheDocument();
  const written = rowOf("Benchmark tasks", "Rename the seeded runs");
  expect(written.getByText("Written by hand")).toBeInTheDocument();
  expect(written.getByText("Never run")).toBeInTheDocument();
  expect(
    await screen.findByText(/1 of 6 runs done. Workflow changed, Asked by hand/),
  ).toBeVisible();
  const nav = within(screen.getByRole("navigation", { name: "Improve" }));
  expect(nav.getByRole("link", { name: "Benchmarks 2" })).toHaveAttribute("aria-current", "page");
});

test("a benchmark task's page charts every measure alike and tells what changed, with its runs and its text", async () => {
  serveImprove();
  renderWithRouter(<BenchmarkTaskView project={PROJECT} taskKey={BENCH} />);

  expect(
    await screen.findByRole("heading", { level: 1, name: "Retire the running label" }),
  ).toBeInTheDocument();
  expect(await screen.findByText(/2 of 3 succeeded,/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Run" })).toBeDisabled(); // up to date
  for (const name of [
    "Succeeded, oldest first: 100%, 100%, 67%",
    "Cost, oldest first: $4.00, $3.20, $2.88",
    "Machine time, oldest first: 10m 00s, 10m 00s, 12m 00s",
    "Code quality, oldest first: 0.8, 0.8, 0.8",
  ]) {
    expect(screen.getByRole("img", { name })).toBeInTheDocument();
  }
  expect(screen.queryByRole("img", { name: /^CI fixes/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show 1 more score" }));
  expect(screen.getByRole("img", { name: "CI fixes, oldest first: 1, 1, 1" })).toBeInTheDocument();
  expect(rowOf("History", "Workflow changed").getByText("$3.20")).toBeInTheDocument();
  expect(rowOf("History", "Run again").getByText("−10%")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "verify_tool" }));
  expect(rowOf("History", "tool").getByText("−33%")).toBeInTheDocument(); // against the default's $3

  fireEvent.click(screen.getByRole("tab", { name: "Runs 15" }));
  expect(within(screen.getByRole("table", { name: "Runs" })).getAllByRole("row")).toHaveLength(16);

  fireEvent.click(screen.getByRole("tab", { name: "Task" }));
  expect(screen.getByRole("region", { name: "Description, as copied" })).toHaveTextContent(
    "Drop fact:running everywhere.",
  );
  expect(screen.getByRole("link", { name: "a41e0c7" })).toHaveAttribute(
    "href",
    `https://github.com/example/demo/commit/${TASK.base_sha?.["example/demo"] ?? ""}`,
  );
});

test("while its first runs go, a benchmark task's page shows them in place of charts", async () => {
  serveImprove();
  server.use(
    http.get("/api/v1/projects/{project}/benchmarks/tasks/{key}", ({ response }) =>
      response(200).json({
        ...TASK,
        progress: { state: "running", runs_ended: 1, repetitions: 3 },
      }),
    ),
    http.get("/api/v1/projects/{project}/benchmarks/tasks/{key}/points", ({ response }) =>
      response(200).json([
        point(1, {
          runs: 1,
          running: 1,
          succeeded: 1,
          run_list: [benchRun("a", 1), benchRun("b", 2, { status: "running", outcome: null })],
        }),
      ]),
    ),
  );
  renderWithRouter(<BenchmarkTaskView project={PROJECT} taskKey={BENCH} />);

  expect(await screen.findByText("Running, 1 of 3")).toBeInTheDocument();
  expect(await screen.findByText(/Each version is run 3 times/)).toBeInTheDocument();
  expect(rowOf("Runs", "Running")).toBeDefined();
  expect(screen.queryByRole("img", { name: /^Cost/ })).toBeNull();
});

test("Delete asks first, then goes back to the list", async () => {
  serveImprove();
  let deleted: string | undefined;
  server.use(
    http.delete("/api/v1/projects/{project}/benchmarks/tasks/{key}", ({ params, response }) => {
      deleted = params.key;
      return response(200).json(TASK);
    }),
  );
  const { router } = renderWithRouter(<BenchmarkTaskView project={PROJECT} taskKey={BENCH} />);

  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  expect(deleted).toBeUndefined();
  const dialog = within(screen.getByRole("dialog", { name: "Delete this benchmark task?" }));
  fireEvent.click(dialog.getByRole("button", { name: "Delete" }));

  await expect.poll(() => router.state.location.pathname).toBe("/projects/demo/improve/benchmarks");
  expect(deleted).toBe(BENCH);
});
