import { expect, test } from "vitest";

import { insightsChips, withoutChip } from "@/lib/insights-chips";
import { parseRunsSearch, runsQuery } from "@/lib/runs-search";

test("a hand-edited URL keeps only valid filters", () => {
  expect(
    parseRunsSearch({
      status: "running",
      outcome: "bogus",
      page: 0,
      from: "2026-13-45",
      workflow: [2, "standard", " ", 2],
    }),
  ).toEqual({ status: "running", workflow: ["2", "standard"] });
});

test("the days run from local midnight to the end of the last day; a page asks one row more", () => {
  const query = runsQuery({ from: "2026-11-01", to: "2026-11-30", page: 3 });
  expect(query).toEqual({
    limit: 51,
    offset: 100,
    since: new Date(2026, 10, 1).toISOString(),
    until: new Date(2026, 11, 1).toISOString(),
  });
});

test("an Insights link's filters parse from the URL, as the router hands them over", () => {
  expect(
    parseRunsSearch({
      workflow: "standard",
      version: 7,
      range: "30d",
      day: "2026-11-30",
      stage: "checks",
      min_attempts: "2",
      failed_stage: "checks",
      needed_person: true,
      merge: "auto_merged",
      bucket: "failed",
      sort: "duration",
    }),
  ).toEqual({
    workflow: ["standard"],
    version: 7,
    range: "30d",
    day: "2026-11-30",
    stage: "checks",
    min_attempts: 2,
    failed_stage: "checks",
    needed_person: true,
    merge: "auto_merged",
    bucket: "failed",
    sort: "duration",
  });
});

test("what means nothing alone is dropped: attempts without a stage, a version without one workflow", () => {
  expect(
    parseRunsSearch({
      attempts: 2,
      version: 3,
      workflow: ["plan", "standard"],
      range: "1y",
      day: "2026-02-30",
      needed_person: "maybe",
      bucket: "merged",
      sort: "name",
    }),
  ).toEqual({ workflow: ["plan", "standard"] });
});

test("range and day are UTC days and narrow each other; the Insights filters pass through", () => {
  const now = new Date("2026-12-02T15:00:00Z");
  expect(
    runsQuery({ range: "7d", stage: "checks", attempts: 2, needed_person: false }, now),
  ).toEqual({
    limit: 51,
    offset: 0,
    since: "2026-11-26T00:00:00.000Z",
    stage: "checks",
    attempts: 2,
    needed_person: false,
  });
  expect(runsQuery({ range: "30d", day: "2026-11-30", bucket: "other" }, now)).toEqual({
    limit: 51,
    offset: 0,
    since: "2026-11-30T00:00:00.000Z",
    until: "2026-12-01T00:00:00.000Z",
    bucket: "other",
  });
});

test("with merged, range and day count the merge's day: change sets merged per day's runs", () => {
  const now = new Date("2026-12-02T15:00:00Z");
  expect(parseRunsSearch({ merged: "person", day: "2026-11-28" })).toEqual({
    merged: "person",
    day: "2026-11-28",
  });
  expect(runsQuery({ range: "30d", day: "2026-11-28", merged: "person" }, now)).toEqual({
    limit: 51,
    offset: 0,
    merged_by: "person",
    merged_since: "2026-11-28T00:00:00.000Z",
    merged_until: "2026-11-29T00:00:00.000Z",
  });
  expect(runsQuery({ range: "7d", merged: "no_person", from: "2026-11-01" }, now)).toEqual({
    limit: 51,
    offset: 0,
    since: new Date(2026, 10, 1).toISOString(),
    merged_by: "no_person",
    merged_since: "2026-11-26T00:00:00.000Z",
  });
  expect(insightsChips({ merged: "no_person" }).map((chip) => [chip.label, chip.value])).toEqual([
    ["Merged", "No human action"],
  ]);
});

test("ended_day and cost_day are UTC days on the run's end and its costed steps; the range counts that time", () => {
  const now = new Date("2026-12-02T15:00:00Z");
  expect(parseRunsSearch({ ended_day: "2026-11-28", cost_day: "2026-02-30" })).toEqual({
    ended_day: "2026-11-28",
  });
  expect(runsQuery({ range: "30d", ended_day: "2026-11-28", sort: "duration" }, now)).toEqual({
    limit: 51,
    offset: 0,
    ended_since: "2026-11-28T00:00:00.000Z",
    ended_until: "2026-11-29T00:00:00.000Z",
    sort: "duration",
  });
  expect(runsQuery({ range: "7d", cost_day: "2026-11-28", from: "2026-11-01" }, now)).toEqual({
    limit: 51,
    offset: 0,
    since: new Date(2026, 10, 1).toISOString(),
    cost_since: "2026-11-28T00:00:00.000Z",
    cost_until: "2026-11-29T00:00:00.000Z",
  });
  expect(
    insightsChips({ ended_day: "2026-11-28" }).map((chip) => [chip.label, chip.value]),
  ).toEqual([["Ended on", "2026-11-28"]]);
});

test.each([
  ["ended", "ended_since", "Ended in"],
  ["cost", "cost_since", "Cost in"],
] as const)(
  "range_time %s: the range counts that time, not the creation, and its chip says so and removes both",
  (range_time, since, label) => {
    const now = new Date("2026-12-02T15:00:00Z");
    const search = parseRunsSearch({ range: "7d", range_time, sort: "cost" });
    expect(runsQuery(search, now)).toEqual({
      limit: 51,
      offset: 0,
      [since]: "2026-11-26T00:00:00.000Z",
      sort: "cost",
    });
    expect(insightsChips(search)[0]).toEqual({ key: "range", label, value: "7 days" });
    expect(withoutChip(search, "range")).toEqual({ sort: "cost" });
    expect(parseRunsSearch({ range_time })).toEqual({}); // it means nothing without a range
  },
);

test("removing the stage chip removes the attempts counted there", () => {
  const search = { workflow: ["standard"], version: 2, stage: "checks", attempts: 2, page: 3 };
  expect(insightsChips(search).map((chip) => [chip.label, chip.value])).toEqual([
    ["Workflow", "standard"],
    ["Version", "v2"],
    ["Stage", "checks"],
    ["Attempts", "2"],
  ]);
  expect(withoutChip(search, "stage")).toEqual({ workflow: ["standard"], version: 2 });
  expect(withoutChip(search, "workflow")).toEqual({ stage: "checks", attempts: 2 });
});
