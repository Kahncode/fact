import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { DrillLink } from "@/components/insights/drill-link";
import { drillOf as searchOf } from "@/test/drill";
import { renderWithRouter } from "@/test/render";

test("a count links to its project's runs, filtered by its workflow, version, range and filter", async () => {
  renderWithRouter(
    <DrillLink
      project="demo"
      workflow="standard"
      version={7}
      range="30d"
      filter={{ stage: "checks", failed_stage: "checks" }}
    >
      23
    </DrillLink>,
  );

  expect(searchOf(await screen.findByRole("link", { name: "23" }))).toEqual({
    path: "/projects/demo/runs",
    workflow: ["standard"],
    version: 7,
    range: "30d",
    stage: "checks",
    failed_stage: "checks",
  });
});

test("on the overview a count carries its range and filter alone", async () => {
  renderWithRouter(
    <DrillLink
      project="demo"
      version={2}
      range="7d"
      filter={{ needed_person: true, day: undefined }}
    >
      4
    </DrillLink>,
  );

  expect(searchOf(await screen.findByRole("link", { name: "4" }))).toEqual({
    path: "/projects/demo/runs",
    range: "7d",
    needed_person: true,
  });
});
