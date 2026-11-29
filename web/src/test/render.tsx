import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

// A fresh cache per test, and no retries, so a failing request shows its error state at once.
export function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

/** The same, inside a router showing `ui` at every path, for components that link or navigate. */
export function renderWithRouter(ui: ReactElement) {
  const root = createRootRoute({ component: () => ui, notFoundComponent: () => ui });
  const router = createRouter({ routeTree: root, history: createMemoryHistory() });
  return { router, ...renderWithQuery(<RouterProvider router={router} />) };
}
