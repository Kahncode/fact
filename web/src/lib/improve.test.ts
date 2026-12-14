import { expect, test } from "vitest";

import { point } from "@/components/improve/improve.fixtures";
import { formatChange, timelineMarks } from "@/lib/improve";

const runtime = (harness_version: string, served_model = "opus") => [
  { harness: "claude-code", harness_version, served_model },
];

test("a timeline marks what changed before each point: config, fact, the harness version, the served model", () => {
  const config = "a".repeat(40);
  const points = [
    point(1, { config_version: config, fact_version: "0.5.1", runtime_versions: runtime("2.3.8") }),
    point(2, {
      config_version: "b".repeat(40),
      fact_version: "0.5.1",
      runtime_versions: runtime("2.3.8"),
    }),
    point(3, {
      config_version: "b".repeat(40),
      fact_version: "0.5.2",
      runtime_versions: runtime("2.3.8"),
    }),
    point(4, {
      config_version: "b".repeat(40),
      fact_version: "0.5.2",
      runtime_versions: runtime("2.4.0"),
    }),
    point(5, {
      config_version: "b".repeat(40),
      fact_version: "0.5.2",
      runtime_versions: runtime("2.4.0", "sonnet"),
    }),
    point(6, {
      config_version: "b".repeat(40),
      fact_version: "0.5.2",
      runtime_versions: runtime("2.4.0", "sonnet"),
    }),
  ];

  expect(timelineMarks(points)).toEqual([
    { index: 1, label: "config bbbbbbb" },
    { index: 2, label: "fact 0.5.2" },
    { index: 3, label: "claude-code 2.4.0" },
    { index: 4, label: "sonnet" },
  ]);
});

test("a change reads in whole percent with a true minus sign", () => {
  expect(formatChange(-0.2)).toBe("−20%");
  expect(formatChange(0.083)).toBe("+8%");
});
