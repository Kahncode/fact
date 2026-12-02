import { expect, test } from "vitest";

import { matchesSearch, parseTasksSearch } from "@/lib/tasks-search";
import { task } from "@/test/fixtures";

test("the planning phase is read from ?planning_phase=", () => {
  expect(parseTasksSearch({ planning_phase: "draft" })).toEqual({ planning_phase: "draft" });
  expect(parseTasksSearch({ planning_phase: "idea" })).toEqual({ planning_phase: "idea" });
  expect(parseTasksSearch({ planning_phase: "drafts" })).toEqual({});
});

test("the planning phase keeps the drafts or the ideas", () => {
  const draft = task({ key: "fact:acme/draft-3", labels: [] });
  const idea = task({ key: "gh:acme/app#4", labels: ["fact:Idea"] });
  const work = task({ key: "gh:acme/app#5", labels: [] });
  const kept = (phase: "draft" | "idea") =>
    [draft, idea, work].filter((each) => matchesSearch(each, { planning_phase: phase }));
  expect(kept("draft")).toEqual([draft]);
  expect(kept("idea")).toEqual([idea]);
});
