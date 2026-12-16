import { expect, test } from "vitest";

import { allowed } from "@/lib/access";
import { commandItems, type CommandContext } from "@/lib/commands";

// The search box lists nothing the viewer's role cannot do (`@/lib/access`): a viewer no action (its Inbox reads), a
// member no Settings, an admin all of it.

function context(access: "read" | "write" | "admin", signedIn = true): CommandContext {
  return {
    project: "demo",
    projects: [],
    recent: [],
    actions: [{ id: "run:add-instruction", label: "Add instruction", run: () => undefined }],
    found: undefined,
    allowed: allowed({ access, signedIn }),
  };
}

const READER_PAGES = [
  "Go to Home",
  "Go to Inbox",
  "Go to Chats",
  "Go to Tasks",
  "Go to Runs",
  "Go to Insights",
  "Go to Benchmarks",
  "Go to Experiments",
  "Go to Scorers",
];

test("a public project's visitor gets every page but Settings, and no action", () => {
  const labels = commandItems("", context("read", false)).map((item) => item.label);
  expect(labels).toEqual(expect.arrayContaining(READER_PAGES));
  expect(labels).not.toContain("Go to Settings");
  expect(labels).not.toContain("Add instruction");
});

test.each([
  ["read", READER_PAGES],
  ["write", ["Add instruction", "Go to Home", "Go to Inbox", "Go to Runs", "Go to Insights"]],
  ["admin", ["Add instruction", "Go to Inbox", "Go to Settings"]],
] as const)("for %s access, the box lists only what the role may do", (access, includes) => {
  const labels = commandItems("", context(access)).map((item) => item.label);
  expect(labels).toEqual(expect.arrayContaining([...includes]));
  if (access !== "admin") expect(labels).not.toContain("Go to Settings");
  if (access === "read") expect(labels).not.toContain("Add instruction");
});

test("outside a project, another project's Settings is listed only to its admin", () => {
  const projects = [
    { name: "mine", allowed: allowed({ access: "admin", signedIn: true }) },
    { name: "theirs", allowed: allowed({ access: "write", signedIn: true }) },
  ];
  const items = commandItems("settings", { ...context("admin"), project: undefined, projects });
  expect(
    items.filter((item) => item.label === "Go to Settings").map((item) => item.project),
  ).toEqual(["mine"]);
});
