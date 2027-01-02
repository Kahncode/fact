import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { NARROW_QUERY } from "@/lib/narrow";
import { Harness, RUN, serve, step } from "@/routes/run.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The run page on a narrow window (docs/spec/ui-runs.md, On a narrow window): what a layout check cannot show, the
// browser's scenarios being `e2e/run.narrow.spec.ts`.

beforeEach(() => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === NARROW_QUERY,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
});

function serveSteps(steps: typeof RUN.steps) {
  serve();
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json({ ...RUN, steps })),
  );
}

test("a step's row says its attempt and how many of its checks failed", async () => {
  serveSteps([
    step({ id: "s1", attempt: 2 }),
    step({
      id: "s2",
      stage_id: "wait_for_ci",
      name: "Wait for CI",
      executor: "github",
      outcome: "failed_checks",
      cost_usd: null,
      started_at: "2026-11-01T10:10:00Z",
      ended_at: "2026-11-01T10:12:00Z",
      outputs: { checks: 3, failures: [{ name: "lint" }] },
    }),
  ]);
  renderWithRouter(<Harness />);

  const rows = within(await screen.findByRole("list", { name: "Steps" })).getAllByRole("button");
  expect(rows.map((row) => row.textContent)).toEqual([
    "ImplementPassed10m 00s$0.40attempt 2",
    "Wait for CIChecks failed2m 00s1 of 3 failed",
  ]);
});

test("the usage names its cost folded, and an opened item lists its tokens", async () => {
  serveSteps([
    step({ id: "s1", tokens_in: 1000, tokens_out: 100, cache_read_tokens: 4000 }),
    step({ id: "s2", attempt: 2, cost_usd: "0.6" }),
  ]);
  renderWithRouter(<Harness />);

  expect(await screen.findByText("2 sessions, $1.00")).toBeInTheDocument();
  const items = within(screen.getByRole("list", { name: "Usage", hidden: true })).getAllByRole(
    "listitem",
    { hidden: true },
  );
  expect(items.map((item) => item.querySelector("summary")?.textContent)).toEqual([
    expect.stringMatching(/^Implementclaude-code \/ sonnet12 turns.*\$0\.40/),
    expect.stringMatching(/^Implement, attempt 2claude-code \/ sonnet12 turns.*\$0\.60/),
    expect.stringMatching(/^Total.*\$1\.00/),
  ]);
  expect(items[0]?.querySelector("dl")).toHaveTextContent(/Cache read4K.*Output100/);
});

test("a gate's page shows its details, with no output to pick", async () => {
  serveSteps([step({ id: "s1", stage_id: "gate", name: "Approve", executor: "gate" })]);
  renderWithRouter(<Harness />);

  const row = await screen.findByRole("button", { name: /Approve/ });
  fireEvent.click(row);
  const page = await screen.findByRole("main", { name: "Step Approve" });
  expect(within(page).getByText("Waiting for you")).toBeInTheDocument();
  expect(within(page).queryByRole("button", { name: /^Output/ })).not.toBeInTheDocument();
});
