import { fireEvent, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { TASKS_PAGE as FINISHED_PAGE } from "@/api/task-list-queries";
import { FinishedView } from "@/components/tasks/finished-tasks";
import type { TasksSearch } from "@/lib/tasks-search";
import { task, taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The Tasks page's Finished view: the API filters and pages the closed tasks; the view asks for the next page.

function closed(n: number) {
  return task({
    key: `gh:acme/app#${String(n)}`,
    id: String(n),
    title: `Closed ${String(n)}`,
    state: "closed",
    close_reason: "completed",
    queue: null,
    position: null,
  });
}

function Page() {
  const [search, setSearch] = useState<TasksSearch>({ view: "finished" });
  return <FinishedView project="acme" search={search} onSearchChange={setSearch} />;
}

test("loads the next page on demand and sends the filters to the API", async () => {
  const asked: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ query, request, response }) => {
      asked.push(new URL(request.url).search.slice(1));
      const offset = Number(query.get("offset") ?? 0);
      const all = Array.from({ length: FINISHED_PAGE + 2 }, (_, at) => closed(at + 1));
      const matching = query.get("type") === "bug" ? all.slice(0, 1) : all;
      return response(200).json(
        taskPage(matching.slice(offset, offset + FINISHED_PAGE), matching.length),
      );
    }),
    http.get("/api/v1/projects/{project}/task-labels", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/tracker", ({ response }) =>
      response(200).json({ task_source_type: "github", tasks_url: null, search_url: null }),
    ),
  );

  renderWithRouter(<Page />);

  const table = await screen.findByRole("table", { name: "Finished" });
  expect(within(table).getAllByRole("row")).toHaveLength(FINISHED_PAGE + 1); // its header row
  fireEvent.click(screen.getByRole("button", { name: "Load more" }));
  await screen.findByText(`Closed ${String(FINISHED_PAGE + 2)}`);
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull(); // every one is loaded

  fireEvent.change(screen.getByRole("combobox", { name: "Type" }), { target: { value: "bug" } });
  await expect.poll(() => screen.getAllByRole("row")).toHaveLength(2);
  expect(asked).toEqual([
    `scope=closed&limit=${String(FINISHED_PAGE)}&offset=0`,
    `scope=closed&limit=${String(FINISHED_PAGE)}&offset=${String(FINISHED_PAGE)}`,
    `scope=closed&type=bug&limit=${String(FINISHED_PAGE)}&offset=0`,
  ]);
});
