import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { BottomBar } from "@/components/shell/bottom-bar";
import { AccessContext, type Viewing } from "@/lib/access";
import { http, server } from "@/test/server";

test("More opened while the session loads stays open once it is known, Settings added", async () => {
  server.use(
    http.get("/api/v1/projects", ({ response }) => response(200).json([])),
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json({ items: [], count: 0 }),
    ),
    http.get("/api/v1/project-activity", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/chats", ({ response }) => response(200).json([])),
  );
  let know: (viewing: Viewing) => void = () => undefined;
  function Shell() {
    const [viewing, setViewing] = useState<Viewing>({ access: "read", signedIn: undefined });
    know = setViewing;
    return (
      <AccessContext value={viewing}>
        <BottomBar project="acme" />
      </AccessContext>
    );
  }
  const router = createRouter({
    routeTree: createRootRoute({ component: Shell }),
    history: createMemoryHistory({ initialEntries: ["/projects/acme"] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );

  fireEvent.click(await screen.findByRole("button", { name: "More" }));
  expect(screen.getByRole("dialog", { name: "More" })).toBeVisible();
  act(() => {
    know({ access: "admin", signedIn: true });
  });

  const more = screen.getByRole("dialog", { name: "More" });
  expect(
    within(more)
      .getAllByRole("link")
      .map((link) => link.textContent),
  ).toEqual(["Runs", "Insights", "Improve", "Settings"]);
});
