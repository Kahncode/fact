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
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(422).json({
        detail: [{ loc: ["path", "key"], msg: "not a task key", type: "value_error" }],
      }),
    ),
  );
}

// the app's own query client, retries included, so the test sees how long the error takes to show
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
  serveRefusal();
  renderTask("task:seed-running");

  const section = await screen.findByRole("region", { name: "Task" });
  // findBy waits 1 s: the default retries' backoff alone would take 7 s
  expect(await screen.findByText("Could not load task:seed-running.")).toBeInTheDocument();
  expect(section).not.toHaveTextContent("Loading the task…");
  expect(screen.getByRole("button", { name: /Try again/ })).toBeInTheDocument();
});
