import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ScoresSection } from "@/components/run/scores";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The run page's Scores: shown under Usage only when the run has scores, one row each.

function serve(scores: Schemas["ScoreOut"][]) {
  server.use(
    http.get("/api/v1/runs/{run_id}/scores", ({ response }) => response(200).json(scores)),
  );
}

const JUDGED: Schemas["ScoreOut"] = {
  name: "quality",
  value: 0.8125,
  scorer: "code_quality",
  scorer_version: "3f9a1c2b7e5d",
  scoring_run_id: "r-score",
  note: "Small, focused change.",
  recorded_at: "2026-12-13T12:00:00Z",
};

test("a run with scores lists each: name, value, scorer and version, and a link to the scoring run", async () => {
  serve([
    JUDGED,
    {
      ...JUDGED,
      name: "lines",
      value: 42,
      scorer: null,
      scorer_version: null,
      scoring_run_id: null,
      note: null,
    },
  ]);
  renderWithRouter(<ScoresSection runId="r1" project="demo" />);

  const table = await screen.findByRole("table", { name: "Scores" });
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows.map((row) => row.textContent)).toEqual([
    "quality0.813code_quality @ 3f9a1c2r-score",
    "lines42——",
  ]);
  expect(within(table).getByRole("link", { name: "r-score" })).toHaveAttribute(
    "href",
    "/projects/demo/runs/r-score",
  );
});

test("a run without scores shows no Scores section", async () => {
  let asked = false;
  server.use(
    http.get("/api/v1/runs/{run_id}/scores", ({ response }) => {
      asked = true;
      return response(200).json([]);
    }),
  );
  renderWithRouter(<ScoresSection runId="r1" project="demo" />);

  await expect.poll(() => asked).toBe(true);
  expect(screen.queryByRole("heading", { name: "Scores" })).not.toBeInTheDocument();
});
