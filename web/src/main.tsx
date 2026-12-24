import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { startErrorReports } from "@/lib/error-reports";
import { createQueryClient } from "@/lib/query-client";
import { applyTheme, followSystemTheme } from "@/lib/theme";
import { router } from "@/router";
import "@/styles/index.css";

// index.html's inline script set the theme before first paint; this keeps it following the system's while the choice
// is System, and applies a choice another tab saved.
applyTheme();
followSystemTheme();
window.addEventListener("storage", () => {
  applyTheme();
});

const queryClient = createQueryClient();
// Sentry starts once the API said where to report (`GET /api/v1/version`); the page does not wait for it.
void startErrorReports(queryClient);

const root = document.getElementById("root");
if (!root) {
  throw new Error("missing #root element");
}

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
