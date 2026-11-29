import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { layoutTimeline } from "@/lib/timeline";

const T0 = Date.parse("2026-11-01T10:00:00Z");

function step(
  stage: string,
  attempt: number,
  fromMin: number,
  toMin: number,
  kind = "agent",
): Schemas["StepOut"] {
  return {
    id: `${stage}-${String(attempt)}`,
    run_id: "r1",
    stage_id: stage,
    name: null,
    kind,
    attempt,
    status: "finished",
    outcome: "passed",
    harness: null,
    model: null,
    queued_at: null,
    started_at: new Date(T0 + fromMin * 60_000).toISOString(),
    ended_at: new Date(T0 + toMin * 60_000).toISOString(),
    wait_seconds: 0,
    tokens_in: 0,
    tokens_out: 0,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: null,
    usage_partial: false,
    turns: null,
    peak_context_tokens: null,
    log_ref: null,
    transcript_ref: null,
    outputs: null,
  };
}

const MANIFEST: Schemas["ManifestStage"][] = [
  { id: "implement", label: "Implement", kind: "agent" },
  { id: "checks", label: "Checks", kind: "shell", loops_to: "implement" },
  { id: "wait_for_review", label: "Wait for review", kind: "github" },
];

test("rows follow the manifest, a loop's attempts share their stage's row, and an unlisted stage comes last", () => {
  const steps = [
    step("implement", 1, 0, 10),
    step("checks", 1, 10, 12),
    step("implement", 2, 12, 20),
    step("cleanup", 1, 20, 21),
  ];
  const timeline = layoutTimeline(MANIFEST, steps, new Date(T0));
  expect(timeline.rows.map((row) => row.stage)).toEqual([
    "implement",
    "checks",
    "wait_for_review",
    "cleanup",
  ]);
  expect(timeline.bars.filter((bar) => bar.row === 0).map((bar) => bar.step.attempt)).toEqual([
    1, 2,
  ]);
  expect(timeline.breaks).toEqual([]);
  expect(timeline.bars[0]?.left).toBe(0);
  expect(timeline.bars[1]?.left).toBeCloseTo((10 / 21) * 100);
});

test("days waiting for a review are shortened with a break, so the active work keeps most of the width", () => {
  const steps = [
    step("implement", 1, 0, 20),
    step("wait_for_review", 1, 20, 20 + 3 * 24 * 60, "github"),
    step("implement", 2, 20 + 3 * 24 * 60, 30 + 3 * 24 * 60),
  ];
  const timeline = layoutTimeline(MANIFEST, steps, new Date(T0));
  const [first, wait, second] = timeline.bars;
  expect(wait?.wait).toBe(true);
  expect(first?.wait).toBe(false);
  // 30 minutes of work, and the 3-day wait counted as 7.5 minutes (a quarter of the active time)
  expect(first?.width).toBeCloseTo((20 / 37.5) * 100);
  expect(second?.width).toBeCloseTo((10 / 37.5) * 100);
  expect(timeline.breaks).toHaveLength(1);
  expect(wait?.breaks[0]).toBeCloseTo(50); // the break mark at the middle of the wait
});
