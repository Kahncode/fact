import { expect, test } from "vitest";

import { parseInsightsSearch } from "@/lib/insights";

test("a version is read from the URL only as a whole number on a workflow's dashboard", () => {
  expect(parseInsightsSearch({ workflow: "standard", version: 2 })).toEqual({
    workflow: "standard",
    version: 2,
  });
  expect(parseInsightsSearch({ workflow: "standard", version: "1.5" })).toEqual({
    workflow: "standard",
  });
  expect(parseInsightsSearch({ workflow: "standard", version: 0 })).toEqual({
    workflow: "standard",
  });
  expect(parseInsightsSearch({ version: 2 })).toEqual({}); // the project overview has no versions
});
