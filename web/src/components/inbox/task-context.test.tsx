import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { TaskContext } from "@/components/inbox/task-context";
import { taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

// The inbox item's Task section: a task the API does not give shows an error, never a spinner that waits on.

// the API refuses a key it cannot parse (422), as it did the seed's `task:seed-running`
function serveRefusal() {
  const reads: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ params, response }) => {
      reads.push(params.key);
      return response(422).json({
        detail: [{ loc: ["path", "key"], msg: "not a task key", type: "value_error" }],
      });
    }),
  );
  return reads;
}

// the app's own query client, retries included, so the test sees whether the refusal is asked again
function renderTask(taskKey: string) {
  const client = new QueryClient();
  const ui = <TaskContext project="demo" taskKey={taskKey} />;
  const root = createRootRoute({ component: () => ui, notFoundComponent: () => ui });
  const router = createRouter({ routeTree: root, history: createMemoryHistory() });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

test("a task the API refuses shows its error at once, not after the retries", async () => {
  const reads = serveRefusal();
  renderTask("task:seed-running");

  const section = await screen.findByRole("region", { name: "Task" });
  expect(
    await screen.findByText("Could not load task:seed-running: key: not a task key"),
  ).toBeInTheDocument();
  expect(reads).toHaveLength(1); // the default retries would have asked 4 times before the error showed
  expect(section).not.toHaveTextContent("Loading the task…");
  expect(screen.getByRole("button", { name: /Try again/ })).toBeInTheDocument();
});
