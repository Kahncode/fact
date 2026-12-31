import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createBrowserHistory,
  createMemoryHistory,
  createRootRoute,
  createRouter,
  type HistoryState,
  RouterProvider,
} from "@tanstack/react-router";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

// A fresh cache per test, and no retries, so a failing request shows its error state at once. `client` is that cache,
// for a test to do what a change hint from the stream does.
export function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return { client, ...render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>) };
}

/**
 * The same, inside a router showing `ui` at every path, for components that link or navigate; it starts at `path`, with
 * what a navigation there hands over (`state`).
 */
export function renderWithRouter(ui: ReactElement, path = "/", state: HistoryState = {}) {
  const root = createRootRoute({ component: () => ui, notFoundComponent: () => ui });
  const history = createMemoryHistory();
  history.replace(path, state);
  const router = createRouter({ routeTree: root, history });
  return { router, ...renderWithQuery(<RouterProvider router={router} />) };
}

/**
 * The same at `/page`, opened from `/before`, in the browser's own history, whose Back is `window.history.back()`. The
 * test ends with `history.destroy()`.
 */
export function renderInBrowser(ui: ReactElement) {
  const history = createBrowserHistory();
  history.push("/before");
  history.flush(); // two pushes in one tick are one entry
  history.push("/page");
  history.flush();
  const root = createRootRoute({ component: () => ui, notFoundComponent: () => ui });
  const router = createRouter({ routeTree: root, history });
  return { router, history, ...renderWithQuery(<RouterProvider router={router} />) };
}
