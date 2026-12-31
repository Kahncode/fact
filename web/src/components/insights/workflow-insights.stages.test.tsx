import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { open, serve } from "@/components/insights/workflow-insights.fixtures";
import { WORKFLOW, stage as seededStage } from "@/test/workflow-insights";

test("the graph and the stage table point at and pick the same stage, and a node click opens its panel", async () => {
  serve();
  await open();
  const node = await screen.findByRole("button", { name: /^Checks, / });
  const row = within(screen.getByRole("table", { name: "Stages" })).getByRole("row", {
    name: /^Checks/,
  });

  fireEvent.focus(row); // focus counts as pointing at it
  const link = () =>
    screen
      .getByRole("img", { name: "Implement to Checks" })
      .querySelector<SVGPathElement>(".react-flow__edge-path")?.style.stroke;
  expect(link()).toBe("var(--graph-taken)");
  fireEvent.blur(row);
  expect(link()).toBe("var(--graph-untaken)");

  fireEvent.focus(node);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Runs the tests on the change.");
  fireEvent.blur(node);

  fireEvent.click(node);
  expect(node).toHaveAttribute("aria-pressed", "true");
  expect(row).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("complementary", { name: "Stage Checks" })).toHaveTextContent(
    "Runs the tests on the change.",
  );
  fireEvent.click(row); // a second click lets it go
  expect(node).toHaveAttribute("aria-pressed", "false");
  expect(row).toHaveAttribute("aria-selected", "false");
  // it closes after its closing animation
  await waitFor(() => {
    expect(screen.queryByRole("complementary", { name: "Stage Checks" })).toBeNull();
  });

  fireEvent.keyDown(row, { key: "Enter" });
  expect(node).toHaveAttribute("aria-pressed", "true");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(row).toHaveAttribute("aria-selected", "false");
});

test("a segment of the attempts bar and a day of each sparkline say what they show on focus", async () => {
  serve();
  await open();
  const row = within(await screen.findByRole("table", { name: "Stages" })).getByRole("row", {
    name: /^Implement/,
  });

  const segment = within(row).getByRole("img", { name: "Three times: 1 run (25%)" });
  fireEvent.focus(segment);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Three times: 1 run (25%)");
  fireEvent.blur(segment);

  // focused, a sparkline shows its last day with a median; the arrow keys move between days
  const time = within(row).getByRole("img", { name: /^Time per run, day by day/ });
  fireEvent.focus(time);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Nov 29Median 6m 40s2 runs");
  fireEvent.keyDown(time, { key: "ArrowLeft" });
  expect(screen.getByRole("tooltip")).toHaveTextContent("Nov 28No run reached the stage");
  fireEvent.blur(time);

  const cost = within(row).getByRole("img", { name: /^Cost per run, day by day/ });
  fireEvent.focus(cost);
  expect(await screen.findByRole("tooltip")).toHaveTextContent(
    "Nov 29Median $0.502 runs, 1 of unknown cost",
  );
});

test.each([
  [undefined, "Checks", "No run reached this stage in the previous 7 days"],
  [2, "Checks", "No run of v1 reached this stage"],
  [1, "Checks", "No version before v1"],
])(
  "with version %s, a change with nothing to compare against says why",
  async (version, stage, why) => {
    serve();
    await open({ workflow: "standard", ...(version === undefined ? {} : { version }) });
    const row = within(await screen.findByRole("table", { name: "Stages" })).getByRole("row", {
      name: new RegExp(`^${stage}`),
    });
    const dash = within(row).getAllByLabelText(`No change: ${why}`)[0];
    if (!dash) throw new Error("no missing change");
    fireEvent.focus(dash);
    expect(await screen.findByRole("tooltip")).toHaveTextContent(why);
  },
);

test("a change from a previous value of 0 says it was 0, not that no run reached the stage", async () => {
  // the stage's steps all failed before (no machine time counted) and none reported a cost
  serve({
    ...WORKFLOW,
    stages: [seededStage({ previous_machine_seconds_per_run: 0, previous_cost_per_run_usd: "0" })],
  });
  await open();
  const row = within(await screen.findByRole("table", { name: "Stages" })).getByRole("row", {
    name: /^Implement/,
  });
  expect(within(row).queryByLabelText(/No run reached this stage/)).toBeNull();
  const time = within(row).getByLabelText("No change: 0s per run before: no change to take from 0");
  fireEvent.focus(time);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("0s per run before");
  fireEvent.blur(time);
  expect(
    within(row).getByLabelText("No change: $0.00 per run before: no change to take from 0"),
  ).toBeInTheDocument();
});
