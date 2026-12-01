import { expect, test } from "vitest";

import { keyToSync } from "@/lib/command-sync";
import type { CommandContext } from "@/lib/commands";

function task(key: string, project: string) {
  return { key, project, title: key, state: "ready", can_start: false, updated_at: null } as const;
}

const found = {
  projects: [],
  runs: [],
  tasks: [
    task("gh:acme/app#12", "app"),
    task("gh:acme/web#12", "web"),
    task("gh:acme/app#7", "app"),
    task("fact:app/nightly", "app"),
  ],
};

const context: CommandContext = {
  project: undefined,
  projects: [],
  recent: [],
  actions: [],
  found,
  projectOfRepo: (repo) => (repo === "acme/docs" ? "docs" : undefined),
};

test.each([
  ["gh:acme/app#12", { project: "app", key: "gh:acme/app#12" }], // found
  ["gh:acme/docs#3", { project: "docs", key: "gh:acme/docs#3" }], // not mirrored yet: its repository's project
  ["gh:other/repo#3", undefined], // no project to sync it in
  ["acme/docs#3", { project: "docs", key: "gh:acme/docs#3" }], // the same without `gh:`
  ["#7", { project: "app", key: "gh:acme/app#7" }], // one found issue is #7
  ["7", { project: "app", key: "gh:acme/app#7" }], // a bare number, as the search reads it
  ["web#12", { project: "web", key: "gh:acme/web#12" }],
  ["#12", undefined], // two found issues are #12: which one is not guessed
  ["99", undefined], // no found issue is #99: its repository is not guessed
  ["nightly", undefined], // not an issue
])("%s syncs %o", (query, expected) => {
  expect(keyToSync(query, context)).toEqual(expected);
});

test("inside a project, a full key no project's repository holds is synced in that project", () => {
  expect(keyToSync("gh:other/repo#3", { ...context, project: "app" })).toEqual({
    project: "app",
    key: "gh:other/repo#3",
  });
});
