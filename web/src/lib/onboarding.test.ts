import { expect, test } from "vitest";

import { wizardStages } from "@/lib/onboarding";
import { runDetail, step } from "@/test/fixtures";

const MANIFEST = [
  { id: "detect", label: "Detect", executor: "github" as const },
  { id: "configure", label: "Configure", executor: "gate" as const },
  { id: "scaffold", label: "Scaffold", executor: "shell" as const },
  { id: "write", label: "Write", executor: "agent" as const },
];

const places = (run: Parameters<typeof wizardStages>[0]) =>
  wizardStages(run).map((stage) => `${stage.stage}:${stage.place}:${stage.status}`);

test("a run waiting at a gate: the stages before it done, the gate current, the rest to come", () => {
  const run = runDetail({
    manifest: MANIFEST,
    steps: [
      step({ id: "a", stage_id: "detect", executor: "github" }),
      step({ id: "b", stage_id: "configure", executor: "gate", status: "waiting", outcome: null }),
    ],
  });

  expect(places(run)).toEqual([
    "detect:done:passed",
    "configure:current:waiting",
    "scaffold:to_come:not_started",
    "write:to_come:not_started",
  ]);
});

test("an ended run's current stage is where it stopped", () => {
  const run = runDetail({
    status: "finished",
    outcome: "failed",
    manifest: MANIFEST,
    steps: [
      step({ id: "a", stage_id: "detect", executor: "github" }),
      step({ id: "b", stage_id: "configure", executor: "gate" }),
      step({ id: "c", stage_id: "scaffold", executor: "shell", outcome: "failed_error" }),
    ],
  });

  expect(places(run)).toEqual([
    "detect:done:passed",
    "configure:done:passed",
    "scaffold:current:failed",
    "write:to_come:skipped",
  ]);
});
