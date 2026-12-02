import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { allowed, READ_ONLY_HINT, VIEWER_HINT } from "@/lib/access";
import { asReader, asSignedIn, expectReadOnly } from "@/test/read-only";

// The one decision of what a viewer may see and do (`@/lib/access`), and the rule that keeps it the only one.

test.each([
  ["anonymous", { access: "read", signedIn: false }, [false, false, false, false, "public"]],
  ["viewer", { access: "read", signedIn: true }, [false, false, false, true, "reader"]],
  ["member", { access: "write", signedIn: true }, [true, true, false, true, undefined]],
  ["admin", { access: "admin", signedIn: true }, [true, true, true, true, undefined]],
  [
    "unknown session",
    { access: "read", signedIn: undefined },
    [false, false, false, false, undefined],
  ],
] as const)("%s: write, inbox, admin, signed in, banner", (_, viewing, expected) => {
  const { write, inbox, admin, signedIn, banner } = allowed(viewing);
  expect([write, inbox, admin, signedIn, banner]).toEqual(expected);
});

function Controls() {
  return (
    <>
      <Button writes>Run now</Button>
      <Writes>{(off) => <input aria-label="Answer" disabled={off} />}</Writes>
    </>
  );
}

test("a signed-in viewer's calls to action are off, saying their access comes from GitHub", async () => {
  render(asSignedIn("read", <Controls />));
  await expectReadOnly(screen.getByRole("button", { name: "Run now" }), VIEWER_HINT);
  await expectReadOnly(screen.getByRole("textbox", { name: "Answer" }), VIEWER_HINT);
});

test("an anonymous visitor's calls to action say it is a public view", async () => {
  render(asReader(<Controls />));
  await expectReadOnly(screen.getByRole("button", { name: "Run now" }), READ_ONLY_HINT);
});

test("a member's calls to action are on", () => {
  render(asSignedIn("write", <Controls />));
  expect(screen.getByRole("button", { name: "Run now" })).toBeEnabled();
  expect(screen.getByRole("textbox", { name: "Answer" })).toBeEnabled();
});

// Every source file but the decision itself, the shell that hands it down, and the tests.
const SOURCES = import.meta.glob<string>(["/src/**/*.{ts,tsx}", "!/src/**/*.test.{ts,tsx}"], {
  query: "?raw",
  import: "default",
  eager: true,
});
const DECIDE = new Set(["/src/lib/access.ts", "/src/components/shell/app-shell.tsx"]);
const ROLE_CHECK =
  /\baccess\s*[!=]==|[!=]==\s*"(read|write|admin)"|"(viewer|member)"|\bAccessContext\b/;

test("no component decides from the role itself: it asks `useAllowed`", () => {
  const offenders = Object.entries(SOURCES)
    .filter(([path]) => !DECIDE.has(path) && !path.startsWith("/src/test/"))
    .filter(([path]) => path !== "/src/api/schema.ts")
    .filter(([, text]) => ROLE_CHECK.test(text))
    .map(([path]) => path);
  expect(Object.keys(SOURCES).length).toBeGreaterThan(100);
  expect(offenders).toEqual([]);
});
