import { expect, test } from "vitest";

import { allowed } from "@/lib/access";
import { commandItems, type CommandContext } from "@/lib/commands";

// The search box lists nothing the viewer's role cannot do (`@/lib/access`): a viewer no action and no Inbox, a member
// no Settings, an admin all of it.

function context(access: "read" | "write" | "admin"): CommandContext {
  return {
    project: "demo",
    projects: [],
    recent: [],
    actions: [{ id: "run:add-instruction", label: "Add instruction", run: () => undefined }],
    found: undefined,
    allowed: allowed({ access, signedIn: true }),
  };
}

test.each([
  ["read", ["Go to Home", "Go to Tasks", "Go to Runs", "Go to Insights"]],
  ["write", ["Add instruction", "Go to Home", "Go to Inbox", "Go to Runs", "Go to Insights"]],
  ["admin", ["Add instruction", "Go to Inbox", "Go to Settings"]],
] as const)("for %s access, the box lists only what the role may do", (access, includes) => {
  const labels = commandItems("", context(access)).map((item) => item.label);
  expect(labels).toEqual(expect.arrayContaining([...includes]));
  if (access !== "admin") expect(labels).not.toContain("Go to Settings");
  if (access === "read") {
    expect(labels).not.toContain("Go to Inbox");
    expect(labels).not.toContain("Add instruction");
  }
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
