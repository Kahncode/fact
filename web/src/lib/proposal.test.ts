import { expect, test } from "vitest";

import { lineDiff, questionIds, removeTask, type Proposal } from "@/lib/proposal";

const PROPOSAL: Proposal = {
  create: [
    { ref: "epic", title: "epic" },
    { ref: "api", title: "api", parent: "epic" },
    { ref: "ui", title: "ui", parent: "api", depends_on: ["api", "gh:acme/app#3"] },
  ],
  edit: [{ key: "gh:acme/app#4", depends_on: ["api"] }],
};

test("removing a task moves its sub-issues up to its parent and drops it from every dependency", () => {
  expect(removeTask(PROPOSAL, "api")).toEqual({
    create: [
      { ref: "epic", title: "epic", parent: null, depends_on: [] },
      { ref: "ui", title: "ui", parent: "epic", depends_on: ["gh:acme/app#3"] },
    ],
    edit: [{ key: "gh:acme/app#4", parent: null, depends_on: [] }],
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

test("a reply's numbered questions are found once each, bold or not", () => {
  expect(questionIds("Round 2\n\n**2.1** Which?\n2.2 Why? See 2.1.\n- 2.3 How?")).toEqual([
    "2.1",
    "2.2",
    "2.3",
  ]);
});
