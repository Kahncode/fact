import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { NewVersionBanner } from "@/components/shell/new-version-banner";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { http, server } from "@/test/server";

// The banner a built UI shows once the API's commit differs from the first one this page load saw.

function serve(sha: string) {
  server.use(
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.4.2",
        factory_sha: sha,
        local_factory: false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
      }),
    ),
  );
}

function renderBanner(built: boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const reload = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <NewVersionBanner built={built} reload={reload} />
    </QueryClientProvider>,
  );
  return { client, reload };
}

test("a deploy while the page is open shows the banner, and Reload reloads only on its click", async () => {
  serve("a".repeat(40));
  const { client, reload } = renderBanner(true);
  await waitFor(() => {
    expect(client.getQueryData(["version"])).toBeDefined();
  });
  // the first commit seen is the baseline, whatever the UI's own commit is
  expect(screen.queryByRole("status")).not.toBeInTheDocument();

  serve("b".repeat(40));
  await client.refetchQueries({ queryKey: ["version"] });
  expect(await screen.findByText(/A new version of fact is available/)).toBeInTheDocument();
  expect(reload).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Reload" }));
  expect(reload).toHaveBeenCalledOnce();
});

test("the dev server never shows it", async () => {
  serve("a".repeat(40));
  const { client } = renderBanner(false);
  serve("b".repeat(40));
  await client.refetchQueries({ queryKey: ["version"] });
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});
