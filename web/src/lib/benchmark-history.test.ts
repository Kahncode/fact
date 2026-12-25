import { expect, test } from "vitest";

import { benchRun, POINTS, point } from "@/components/improve/improve.fixtures";
import { changesText, comparisonOf, runRows, timelineOf } from "@/lib/benchmark-history";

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

test("a comparison sets each variant beside the default's runs", () => {
  const [tool, base] = comparisonOf(POINTS, "verify_tool");

  expect(tool?.before).toBe(base?.point);
  expect(base?.before).toBeUndefined();
});

test("a comparison that went on through a new version says every version its runs ran on, and each run its own", () => {
  const compared = point(1, {
    ...OLD,
    experiment: "verify_tool",
    variant: "tool",
    run_list: [benchRun("a", 1, OLD), benchRun("b", 2, NEW), benchRun("c", 3, NEW)],
  });

  expect(comparisonOf([compared], "verify_tool")[0]?.changes).toEqual([
    { label: "Workflow", version: "aaaaaaa" },
    { label: "Workflow", version: "bbbbbbb" },
    { label: "fact 0.5.1" },
    { label: "fact 0.5.2" },
  ]);
  expect(runRows([compared]).map(({ what }) => what)).toEqual([
    "verify_tool: tool, Workflow bbbbbbb, fact 0.5.2",
    "verify_tool: tool, Workflow bbbbbbb, fact 0.5.2",
    "verify_tool: tool, Workflow aaaaaaa, fact 0.5.1",
  ]);
});
