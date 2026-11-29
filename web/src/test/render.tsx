import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

function queryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

// A fresh cache per test, and no retries, so a failing request shows its error state at once.
export function renderWithQuery(ui: ReactElement) {
  return render(<QueryClientProvider client={queryClient()}>{ui}</QueryClientProvider>);
}

/** The same, inside a router at `/`, for a component that renders links; find its content with `findBy`. */
export function renderWithRouter(ui: ReactElement) {
  const router = createRouter({
    routeTree: createRootRoute({ component: () => ui }),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  return render(
    <QueryClientProvider client={queryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}
