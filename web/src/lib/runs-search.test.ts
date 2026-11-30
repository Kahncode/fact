import { expect, test } from "vitest";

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
  const query = runsQuery({ from: "2026-11-01", to: "2026-11-30", page: 3 }, undefined);
  expect(query).toEqual({
    limit: 51,
    offset: 100,
    since: new Date(2026, 10, 1).toISOString(),
    until: new Date(2026, 11, 1).toISOString(),
  });
});
