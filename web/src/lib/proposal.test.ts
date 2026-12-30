import { expect, test } from "vitest";

import { lineDiff, removeTask, type Proposal } from "@/lib/proposal";

const PROPOSAL: Proposal = {
  create: [
    { ref: "epic", title: "epic" },
    { ref: "api", title: "api", parent: "epic" },
    { ref: "ui", title: "ui", parent: "api", depends_on: ["api", "gh:acme/app#3"] },
  ],
  edit: [{ key: "gh:acme/app#4", depends_on: ["api"] }],
  close: [],
};

test("removing a task moves its sub-issues up to its parent and drops it from every dependency", () => {
  expect(removeTask(PROPOSAL, "api")).toEqual({
    create: [
      { ref: "epic", title: "epic", parent: null, depends_on: [] },
      { ref: "ui", title: "ui", parent: "epic", depends_on: ["gh:acme/app#3"] },
    ],
    edit: [{ key: "gh:acme/app#4", parent: null, depends_on: [] }],
    close: [],
  });
});

test("a body diff keeps the lines both share", () => {
  expect(lineDiff("goal\nold\nend", "goal\nnew\nend")).toEqual([
    { change: "same", text: "goal" },
    { change: "removed", text: "old" },
    { change: "added", text: "new" },
    { change: "same", text: "end" },
  ]);
});
