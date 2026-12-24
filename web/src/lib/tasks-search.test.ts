import { expect, test } from "vitest";

import {
  listFilters,
  parseTasksSearch,
  showsClosed,
  withState,
  type TasksSearch,
} from "@/lib/tasks-search";
import { FILTER_STATUSES } from "@/lib/task-states";

test("the planning phase filter is gone: ideas are a state, session tasks plain tasks", () => {
  expect(parseTasksSearch({ planning_phase: "draft" })).toEqual({});
});

test("the Status filter is read from ?state= on its states (Closed is not one), and nothing else", () => {
  for (const state of FILTER_STATUSES) expect(parseTasksSearch({ state })).toEqual({ state });
  expect(parseTasksSearch({ state: "closed" })).toEqual({});
  expect(parseTasksSearch({ state: "blocked" })).toEqual({});
  expect(parseTasksSearch({ state: "needs_human" })).toEqual({});
});

test("Done and Dropped list the closed tasks, every other state the open ones", () => {
  const closedOnes = FILTER_STATUSES.filter((state) => showsClosed(withState({}, state)));
  expect(closedOnes).toEqual(["done", "dropped"]);
  const back: TasksSearch = withState({ view: "all", closed: true, state: "done" }, "idea");
  expect(back).toEqual({ view: "all", state: "idea" });
  expect(showsClosed(withState({ closed: true }, undefined))).toBe(true); // All keeps the toggle
});

test("a list asks the API for its scope, its filters and its order; Finished for no state nor order", () => {
  const search: TasksSearch = { view: "all", state: "done", type: "bug", text: "login" };
  const filters = { scope: "closed", type: "bug", text: "login" };
  expect(listFilters(search)).toEqual({ ...filters, shown_state: "done", sort: "priority" });
  expect(listFilters({ ...search, sort: "cost" }, true)).toEqual(filters);
  expect(listFilters({})).toEqual({ scope: "open", sort: "priority" });
});
