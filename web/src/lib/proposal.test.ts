import { expect, test } from "vitest";

import { commitLabel, lineDiff, removeTask, type Proposal } from "@/lib/proposal";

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

const NOTHING: Proposal = { create: [], edit: [], close: [] };
const OWN = "gh:acme/app#4";

test.each<[string, Partial<Proposal>, number, string]>([
  [
    "tasks created, edited and closed, with a spec change",
    {
      create: [{ ref: "a", title: "a" }],
      edit: [{ key: "gh:acme/app#5" }],
      close: [{ key: "gh:acme/app#6", action: "drop", reason: "" }],
    },
    2,
    "Commit 3 tasks",
  ],
  ["one task", { create: [{ ref: "a", title: "a" }] }, 0, "Commit 1 task"],
  ["spec changes alone", {}, 2, "Commit spec"],
  ["the chat's own task alone", { edit: [{ key: OWN }], subject: "updated" }, 0, "Update task"],
  [
    "the chat's own task and a spec change",
    { edit: [{ key: OWN }], subject: "updated" },
    1,
    "Commit 1 task",
  ],
  ["nothing yet", {}, 0, "Commit plan"],
])("the commit button names what it writes: %s", (_, proposal, specFiles, label) => {
  expect(commitLabel({ ...NOTHING, ...proposal }, OWN, specFiles)).toBe(label);
});
