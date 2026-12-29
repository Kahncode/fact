import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { RunGraph } from "@/components/run/run-graph";
import { NODE_STYLES } from "@/lib/run-graph";
import { step } from "@/test/fixtures";

const MANIFEST: Schemas["ManifestStage"][] = [
  {
    id: "implement",
    label: "Implement",
    executor: "agent",
    place: "main_path",
    hidden_until_started: false,
  },
  {
    id: "checks",
    label: "Checks",
    executor: "shell",
    place: "main_path",
    hidden_until_started: false,
    loops_to: "implement",
  },
  {
    id: "wait_for_review",
    label: "Wait for review",
    executor: "github",
    place: "main_path",
    hidden_until_started: false,
  },
];

// implement and checks ran twice (the first checks failed); the second checks is running
const STEPS = [
  step({ id: "i1", stage_id: "implement", attempt: 1, outcome: "passed" }),
  step({ id: "c1", stage_id: "checks", attempt: 1, outcome: "failed_checks" }),
  step({ id: "i2", stage_id: "implement", attempt: 2, outcome: "passed" }),
  step({
    id: "c2",
    stage_id: "checks",
    attempt: 2,
    status: "running",
    outcome: null,
    ended_at: null,
  }),
];

const NOW = new Date("2026-11-01T11:00:00Z");

test("a loop draws a back-arrow and an attempt badge on each stage that ran again", () => {
  const { container } = render(
    <RunGraph
      manifest={MANIFEST}
      run={{ status: "running", outcome: null, steps: STEPS }}
      now={NOW}
      onSelect={vi.fn()}
    />,
  );

  expect(screen.getByRole("img", { name: "Checks loops back to Implement" })).toHaveClass(
    "react-flow__edge-loop",
  );
  expect(screen.getByRole("img", { name: "Implement to Checks" })).toBeInTheDocument();
  const implement = screen.getByRole("button", { name: /^Implement, Passed, 2 attempts/ });
  expect(implement).toHaveTextContent("×2");
  expect(screen.getByRole("button", { name: /^Checks, Running, 2 attempts/ })).toHaveTextContent(
    "×2",
  );
  const waiting = screen.getByRole("img", { name: "Wait for review, Not started" });
  expect(waiting).not.toHaveTextContent("×");
  expect(container.querySelectorAll("[data-badge=attempts]")).toHaveLength(2);
});

test("the edges the run took are drawn apart from the ones it did not take", () => {
  // implement -> checks -> implement -> checks; wait_for_review never ran
  const { container } = render(
    <RunGraph
      manifest={MANIFEST}
      run={{ status: "running", outcome: null, steps: STEPS }}
      now={NOW}
    />,
  );

  const taken = [...container.querySelectorAll(".react-flow__edge.taken")].map((edge) =>
    edge.getAttribute("aria-label"),
  );
  expect(taken.sort()).toEqual(["Checks loops back to Implement", "Implement to Checks"]);
  expect(screen.getByRole("img", { name: "Checks to Wait for review" })).not.toHaveClass("taken");
});

test("each status takes its style", () => {
  const steps = [
    step({ id: "a", stage_id: "a", outcome: "passed" }),
    step({ id: "b", stage_id: "b", outcome: "failed_error" }),
    step({ id: "c", stage_id: "c", status: "waiting", outcome: null, ended_at: null }),
    step({
      id: "d",
      stage_id: "d",
      status: "running",
      outcome: null,
      ended_at: null,
    }),
  ];
  const stages = ["a", "b", "skipped", "c", "d", "e"].map((id) => ({
    id,
    label: id,
    executor: "agent" as const,
    place: "main_path" as const,
    hidden_until_started: false,
  }));
  render(
    <RunGraph manifest={stages} run={{ status: "running", outcome: null, steps }} now={NOW} />,
  );

  const expected = {
    a: "passed",
    b: "failed",
    skipped: "skipped", // a later stage ran
    c: "waiting",
    d: "running",
    e: "not_started",
  } as const;
  for (const [stage, status] of Object.entries(expected)) {
    const node = screen.getByRole("img", { name: new RegExp(`^${stage}, `) });
    expect(node).toHaveAttribute("data-status", status);
    expect(node).toHaveClass(...NODE_STYLES[status].split(" "));
  }
});

test("clicking a stage selects its latest attempt", () => {
  const onSelect = vi.fn();
  render(
    <RunGraph
      manifest={MANIFEST}
      run={{ status: "running", outcome: null, steps: STEPS }}
      now={NOW}
      onSelect={onSelect}
    />,
  );

  fireEvent.click(screen.getByRole("button", { name: /^Implement/ }));

  expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: "i2" }));
});

test("without a run the stages show no status and are not clickable", () => {
  render(<RunGraph manifest={MANIFEST} now={NOW} onSelect={vi.fn()} />);

  const graph = screen.getByRole("region", { name: "Run graph" });
  expect(within(graph).queryByRole("button", { name: /^Implement/ })).toBeNull();
  expect(within(graph).getByRole("img", { name: "Implement" })).not.toHaveAttribute("data-status");
  // the way back shows only while "Failed" is pressed or pointed at: nothing went along it
  const back = { name: "Checks loops back to Implement" };
  expect(within(graph).queryByRole("img", back)).toBeNull();
  fireEvent.click(within(graph).getByRole("button", { name: "Failed: Checks back to Implement" }));
  expect(within(graph).getByRole("img", back)).toBeInTheDocument();
});

test("one button follows the run, pressed while it does; without a run it only recenters", () => {
  const { unmount } = render(
    <RunGraph
      manifest={MANIFEST}
      run={{ status: "running", outcome: null, steps: STEPS }}
      now={NOW}
    />,
  );

  const follow = screen.getByRole("button", { name: "Follow the run" });
  expect(follow).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByRole("button", { name: "Recenter" })).toBeNull();
  fireEvent.click(follow);
  expect(follow).toHaveAttribute("aria-pressed", "false");
  unmount();

  render(<RunGraph manifest={MANIFEST} now={NOW} />);
  expect(screen.getByRole("button", { name: "Recenter" })).not.toHaveAttribute("aria-pressed");
  expect(screen.queryByRole("button", { name: "Follow the run" })).toBeNull();
});

test("a stage says its session was resumed past a limit while the next stretch runs, or why it ended there", () => {
  const limit = (note: string) => ({ limit: { value: "60 min", note } });
  const steps = [
    step({
      id: "i1",
      stage_id: "implement",
      attempt: 1,
      outcome: "stopped_by_monitor",
      outputs: limit("reached its 60 min limit, resumed (2 of 4)"),
    }),
    step({
      id: "i2",
      stage_id: "implement",
      attempt: 2,
      status: "running",
      outcome: null,
      ended_at: null,
    }),
  ];
  const { rerender } = render(
    <RunGraph
      manifest={MANIFEST}
      run={{ status: "running", outcome: null, steps }}
      now={NOW}
      onSelect={vi.fn()}
    />,
  );
  expect(screen.getByRole("button", { name: /^Implement, Running/ })).toHaveTextContent(
    "reached its 60 min limit, resumed (2 of 4)",
  );

  const ended = step({
    id: "i2",
    stage_id: "implement",
    attempt: 2,
    outcome: "stopped_by_monitor",
    outputs: limit("the last 60 min changed nothing"),
  });
  rerender(
    <RunGraph
      manifest={MANIFEST}
      run={{ status: "finished", outcome: "succeeded", steps: [...steps.slice(0, 1), ended] }}
      now={NOW}
      onSelect={vi.fn()}
    />,
  );
  const node = screen.getByRole("button", { name: /^Implement, Failed/ });
  expect(node).toHaveTextContent("the last 60 min changed nothing");
  expect(node).not.toHaveTextContent("resumed");
});

test("a node and a chip say what their step does when focused, and one without a description says nothing", async () => {
  const manifest: typeof MANIFEST = [
    {
      id: "implement",
      label: "Implement",
      executor: "agent",
      place: "main_path",
      hidden_until_started: false,
    },
    {
      id: "checks",
      label: "Checks",
      executor: "shell",
      place: "main_path",
      hidden_until_started: false,
      description: "Runs the tests on the change.",
    },
    {
      id: "fix",
      label: "Fix checks",
      executor: "agent",
      place: "alternative_path",
      hidden_until_started: false,
      leaves_from: "checks",
      returns_to: "implement",
      description: "Fixes what the tests found.",
    },
  ];
  const steps = STEPS.filter((each) => each.stage_id === "checks");
  render(
    <RunGraph
      manifest={manifest}
      run={{ status: "running", outcome: null, steps }}
      now={NOW}
      onSelect={vi.fn()}
    />,
  );

  const node = screen.getByRole("button", { name: /^Checks, / });
  fireEvent.focus(node);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Runs the tests on the change.");
  fireEvent.blur(node);
  expect(screen.queryByRole("tooltip")).toBeNull();

  // a step that never ran opens nothing, and still takes focus to say what it does
  const chip = screen.getByRole("img", { name: /^Fix checks, / });
  expect(chip).toHaveAttribute("tabindex", "0");
  fireEvent.focus(chip);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Fixes what the tests found.");
  fireEvent.blur(chip);

  const bare = screen.getByRole("img", { name: /^Implement, / });
  expect(bare).not.toHaveAttribute("tabindex");
  fireEvent.focus(bare);
  expect(screen.queryByRole("tooltip")).toBeNull();
});
