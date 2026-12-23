import { expect, test } from "vitest";

import { waitKeyLabel } from "@/lib/task-waits";

test.each([
  ["gh:acme/app#12", "#12"],
  ["gh:ACME/App#12", "#12"],
  ["gh:acme/docs-site#12", "docs-site#12"],
  ["fact:acme/nightly", "acme/nightly"],
])("a waited-on %s reads %s from gh:acme/app#1", (key, label) => {
  expect(waitKeyLabel(key, "gh:acme/app#1")).toBe(label);
});
