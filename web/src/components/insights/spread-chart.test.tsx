import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { SpreadChart, type SpreadDay } from "@/components/insights/spread-chart";
import { DOLLARS } from "@/components/insights/spread-format";

// One `SpreadChart` for time and cost: its format a prop, durations by default.

const DAYS: SpreadDay[] = [
  { day: "2026-11-27", spread: { median: 0.75, p25: 0.25, p75: 1.5 }, unknown: 0 },
  { day: "2026-11-28", spread: null, unknown: 1 }, // its one run reported no cost: no band, a ring
  { day: "2026-11-29", spread: { median: 3600, p25: 1800, p75: 7200 }, unknown: 0 },
];

function draw(days: readonly SpreadDay[], format?: typeof DOLLARS) {
  render(
    <SpreadChart
      title="Chart"
      id="chart"
      days={days}
      versions={[]}
      picked={undefined}
      highlight={undefined}
      onPickVersion={undefined}
      {...(format && { format })}
    />,
  );
  const image = screen.getByRole("img", { name: /^Chart:/ });
  return {
    // the y labels, not the dates under the axis
    gridlines: () =>
      [...image.querySelectorAll("text")]
        .map((label) => label.textContent)
        .filter((label) => !label.startsWith("Nov")),
    hover: (index: number) => {
      const column = image.querySelectorAll('rect[fill="transparent"]')[index];
      if (!column) throw new Error(`no column ${String(index)}`);
      fireEvent.mouseEnter(column);
    },
  };
}

function legend() {
  return within(screen.getByRole("list", { name: "Chart legend" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

test("in dollars, the scale, the tooltip and the rings of a day of unknown cost read as costs", () => {
  const chart = draw(DAYS.slice(0, 2), DOLLARS);

  expect(chart.gridlines()).toEqual(["$0", "$0.50", "$1", "$1.50"]);
  expect(legend()).toEqual([
    "Median",
    "Half of the runs (25th to 75th percentile)",
    "No cost reported",
  ]);
  chart.hover(0);
  expect(screen.getByRole("tooltip")).toHaveTextContent(
    "Nov 27Median$0.75Half of the runs$0.25 – $1.50",
  );
  chart.hover(1);
  expect(screen.getByRole("tooltip")).toHaveTextContent(/^Nov 28No cost reported1 run$/);
});

test("by default it reads durations, with no ring nor its legend entry", () => {
  const chart = draw(DAYS.slice(2));

  expect(chart.gridlines()).toEqual(["0h", "0.5h", "1h", "1.5h", "2h"]);
  expect(legend()).toEqual(["Median", "Half of the runs (25th to 75th percentile)"]);
});
