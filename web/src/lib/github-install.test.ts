import { expect, test } from "vitest";

import { installReturnPath, installUrlFrom } from "@/lib/github-install";

// The way back from GitHub's install (lib/github-install.ts): `state` comes back as anyone may have written it, so only
// a path of this app is followed.

const ORIGIN = "https://app.sofact.dev";

test.each([
  ["/projects/acme/settings", "/projects/acme/settings"],
  ["/new/project?tab=x", "/new/project?tab=x"],
  [undefined, "/"],
  ["", "/"],
  ["//evil.example", "/"],
  ["https://evil.example/x", "/"],
  ["/\\evil.example", "/"],
  ["javascript:alert(1)", "/"],
  ["/\t/evil.example", "/"], // the URL parser drops the tab, leaving `//evil.example`
])("state %j returns to %j", (state, expected) => {
  expect(installReturnPath(state, ORIGIN)).toBe(expected);
});

test("the install link carries the page it is on, search included, beside the URL's own query", () => {
  const url = new URL(
    installUrlFrom("https://github.com/apps/fact/installations/new?x=1", "/projects/a b?tab=c&d=e"),
  );
  expect(url.searchParams.get("x")).toBe("1");
  expect(url.searchParams.get("state")).toBe("/projects/a b?tab=c&d=e");
});
