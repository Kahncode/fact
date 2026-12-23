// The newest version is the one /docs/agents/ and /llms.txt serve: versions compare by number, not as text.
import { expect, it } from "vitest";
import { compareVersions } from "./agent-pages.ts";

it("orders versions by number", () => {
  expect(["0.27.9", "0.28.0", "0.27.10", "1.0.0"].sort(compareVersions)).toEqual([
    "0.27.9",
    "0.27.10",
    "0.28.0",
    "1.0.0",
  ]);
});
