import { expect, test } from "vitest";

import { tasksFiltersOn } from "@/lib/filters-on";
import type { TasksSearch } from "@/lib/tasks-search";

/** What each chip says, and the filters left once it is removed. */
const chips = (search: TasksSearch, finished = false) =>
  tasksFiltersOn(search, finished).map(({ label, value, without }) => [
    `${label}: ${value}`,
    JSON.parse(JSON.stringify(without)) as unknown,
  ]);

test("a closed state and the closed tasks it lists are one filter, removed together", () => {
  expect(chips({ view: "all", closed: true, state: "done", type: "bug" })).toEqual([
    ["Status: Done", { view: "all", type: "bug" }],
    ["Type: bug", { view: "all", closed: true, state: "done" }],
  ]);
  expect(chips({ view: "all", closed: true })).toEqual([["Show: Closed", { view: "all" }]]);
});

test("the text and the order are no chips, nor is what Finished ignores", () => {
  expect(chips({ view: "all", text: "login", sort: "newest" })).toEqual([]);
  expect(chips({ view: "finished", state: "done", priority: "high" }, true)).toEqual([
    ["Priority: high", { view: "finished", state: "done" }],
  ]);
});
