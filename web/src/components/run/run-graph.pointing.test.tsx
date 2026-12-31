import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { RunGraph } from "@/components/run/run-graph";
import { STANDARD, stepsOf } from "@/test/run-graph";

test("pointing at a stage keeps its links and their ends, and fades the rest and its chips not taken", () => {
  const steps = stepsOf(
    ...["open_pr", "wait_for_ci", "fix_ci", "open_pr", "wait_for_ci", "classify", "label_prs"],
  );
  render(
    <RunGraph
      manifest={STANDARD}
      run={{ status: "running", outcome: null, steps }}
      now={new Date("2026-11-01T12:00:00Z")}
    />,
  );
  const node = (name: RegExp) => screen.getByRole("img", { name });
  const box = (name: RegExp) => node(name).closest(".react-flow__node");
  const edge = (name: string) => screen.getByRole("img", { name });

  // an arrow into a chip the run took, none into one it did not
  expect(edge("Wait for CI to Fix CI").querySelector("[marker-end]")).not.toBeNull();
  expect(edge("Wait for CI to Re-run CI").querySelector("[marker-end]")).toBeNull();

  fireEvent.focus(node(/^Wait for CI, /));
  for (const kept of [
    ...[/^Wait for CI, /, /^Open PR, /, /^Classify, /, /^Fix CI, /].map(box),
    edge("Wait for CI to Fix CI"),
  ])
    expect(kept).not.toHaveClass("opacity-30");
  for (const faded of [
    ...[/^Re-run CI, /, /^Label PRs, /].map(box),
    edge("Wait for CI to Re-run CI"),
    edge("Fix CI back to Open PR"),
  ])
    expect(faded).toHaveClass("opacity-30");

  fireEvent.blur(node(/^Wait for CI, /));
  expect(document.querySelector(".opacity-30")).toBeNull();
});
