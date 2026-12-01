import { expect, test } from "vitest";

import { splitTaskKeys, trackerUrl } from "@/lib/task-key";

const keysIn = (text: string, repo?: string) =>
  splitTaskKeys(text, repo).flatMap((part) => (typeof part === "string" ? [] : [part]));

test.each([
  ["Fixes gh:Kahncode/fact#12 now", [{ key: "gh:Kahncode/fact#12", text: "gh:Kahncode/fact#12" }]],
  ["(after gh:a/b#3.)", [{ key: "gh:a/b#3", text: "gh:a/b#3" }]],
  ["task:M1-02 is no key", []],
  ["gh:a/b#1, gh:a/b#2;", ["gh:a/b#1", "gh:a/b#2"].map((key) => ({ key, text: key }))],
  // runs into a word, a path or another key: not a key of its own
  ["xgh:a/b#1 dir/task:M1 https://x.io/gh:a/b#3", []],
  ["gh:a/b#12x task: none gh:a/b#0", []],
])("splitTaskKeys finds the full keys in %j", (text, expected) => {
  expect(keysIn(text)).toEqual(expected);
});

test("owner/repo#N is a key only in the project's task repository, a bare #N never", () => {
  const text = "See kahncode/fact#7, other/repo#8 and #9.";
  expect(keysIn(text, "Kahncode/fact")).toEqual([
    { key: "gh:Kahncode/fact#7", text: "kahncode/fact#7" },
  ]);
  expect(keysIn(text)).toEqual([]);
});

test("splitTaskKeys keeps the text around the keys whole", () => {
  expect(splitTaskKeys("a gh:o/r#1 b")).toEqual([
    "a ",
    { key: "gh:o/r#1", text: "gh:o/r#1" },
    " b",
  ]);
  expect(splitTaskKeys("no keys")).toEqual(["no keys"]);
});

test("an issue's key names its GitHub page; an internal task has none", () => {
  expect(trackerUrl("gh:Kahncode/fact#12")).toBe("https://github.com/Kahncode/fact/issues/12");
  expect(trackerUrl("fact:fact/nightly")).toBeUndefined();
});
