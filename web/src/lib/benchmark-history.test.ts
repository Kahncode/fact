import { expect, test } from "vitest";

import { POINTS, point } from "@/components/improve/improve.fixtures";
import { changesText, comparisonOf, timelineOf } from "@/lib/benchmark-history";

const runtime = (harness_version: string, served_model = "opus") => [
  { harness: "claude-code", harness_version, served_model },
];
const OLD = { config_version: "a".repeat(40), fact_version: "0.5.1" };
const NEW = { config_version: "b".repeat(40), fact_version: "0.5.2" };

const read = (truncated: boolean) =>
  timelineOf(
    [
      point(1, { ...OLD, runtime_versions: runtime("2.3.8") }),
      point(2, { ...NEW, runtime_versions: runtime("2.3.8") }),
      point(3, { ...NEW, runtime_versions: runtime("2.4.0", "sonnet") }),
      point(4, { ...NEW, runtime_versions: runtime("2.4.0", "sonnet") }),
      point(5, { ...NEW, runtime_versions: [] }), // none of its runs reported yet
    ],
    truncated,
  ).map((entry) => [entry.number, changesText(entry.changes)]);

test("a history says everything that changed before each version's runs, numbered from the second", () => {
  const all = [
    [undefined, "First runs"],
    [1, "Workflow changed, fact 0.5.2"],
    [2, "claude-code 2.4.0, Model: sonnet"],
    [3, "Run again"],
    [4, "Run again"],
  ];

  expect(read(false)).toEqual(all);
  // with older history left out, the oldest read is no first run: it only says what the next changed from
  expect(read(true)).toEqual(all.slice(1));
});

test("a comparison sets each variant beside the default's runs of the same versions", () => {
  const [tool, base] = comparisonOf(POINTS, "verify_tool");

  expect(tool?.before).toBe(base?.point);
  expect(base?.before).toBeUndefined();
});
