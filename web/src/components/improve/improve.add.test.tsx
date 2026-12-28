import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import { PROJECT, serveImprove, TASK } from "@/components/improve/improve.fixtures";
import { useRunActions } from "@/components/run/use-run-actions";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The two ways to add a benchmark task (docs/spec/benchmarks.md, The Benchmarks view): Add task on the list, its task
// found by its number, and Add to benchmarks on a task's run.

const KEY = "gh:example/demo#214";

const found = (task: Pick<Schemas["SearchTask"], "key" | "title"> & { state?: "closed" }) => ({
  state: "ready" as const,
  project: PROJECT,
  updated_at: null,
  ...task,
});

/** Serves the addition, and gives what was asked to be copied. */
function serveAdd(): { asked: string[]; searched: string | null } {
  const seen = { asked: [] as string[], searched: null as string | null };
  serveImprove();
  server.use(
    http.get("/api/v1/search", ({ request, response }) => {
      seen.searched = new URL(request.url).searchParams.get("benchmarkable");
      return response(200).json({
        projects: [],
        runs: [],
        tasks: [
          found({ key: KEY, title: "Retry flaky checks once", state: "closed" }),
          found({ key: "fact:demo/nightly", title: "Nightly" }),
        ],
      });
    }),
    http.post("/api/v1/projects/{project}/benchmarks", async ({ request, response }) => {
      seen.asked.push((await request.json()).task_key ?? "");
      return response(201).json(TASK);
    }),
  );
  return seen;
}

const OPENED = "/projects/demo/improve/benchmarks/fact%3Ademo%2Fbench-1";

test("Add task finds the task to copy by its number and opens its benchmark", async () => {
  const seen = serveAdd();
  const { router } = renderWithRouter(<BenchmarksView project={PROJECT} />);

  fireEvent.click(await screen.findByRole("button", { name: "Add task" }));
  const field = screen.getByRole("combobox", { name: "Task to copy" });
  fireEvent.change(field, { target: { value: "214" } });
  expect(await screen.findByRole("option", { name: /#214\s*Retry flaky/ })).toBeInTheDocument();
  expect(screen.getAllByRole("option")).toHaveLength(1); // no internal task
  fireEvent.keyDown(field, { key: "Enter" });
  expect(field).toHaveValue(KEY);
  fireEvent.submit(screen.getByRole("form", { name: "Add task" }));

  await expect.poll(() => router.state.location.pathname).toBe(OPENED);
  expect(seen.asked).toEqual([KEY]);
  expect(seen.searched).toBe("true"); // the API alone says which tasks can be added
});

function RunActions({ run }: { run: Schemas["RunDetail"] }) {
  const { second, more } = useRunActions(run, PROJECT);
  return (
    <>
      {second}
      {more}
    </>
  );
}

test("a run adds its task to the benchmarks only when its read says it can", async () => {
  const seen = serveAdd();
  const run = { id: "r1", status: "finished" as const, task_key: KEY };
  const { router, unmount } = renderWithRouter(
    <RunActions run={runDetail({ ...run, can_benchmark: true })} />,
  );

  fireEvent.click(await screen.findByRole("button", { name: "Add to benchmarks" }));
  await expect.poll(() => router.state.location.pathname).toBe(OPENED);
  expect(seen.asked).toEqual([KEY]);

  unmount();
  renderWithRouter(<RunActions run={runDetail({ ...run, id: "r2", status: "running" })} />);
  expect(await screen.findByRole("button", { name: "Stop" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Add to benchmarks" })).toBeNull();
});
