// /llms.txt and /llms-full.txt are made from the index of the docs for agents.
import { expect, it } from "vitest";
import { llms, llmsFull } from "./agent-pages.ts";

const PAGES = new Map([
  ["a.md", "# A\n"],
  ["b.md", "# B, see [A](a.md)\n"],
  ["index.md", "# fact\n\n- [B](b.md): b\n- [A](a.md): a\n"],
]);

it("links every page of the index in full in llms.txt, and the bundle", () => {
  expect(llms(PAGES, new URL("https://sofact.dev/"))).toBe(
    "# fact\n\n- [B](https://sofact.dev/docs/agents/b.md): b\n- [A](https://sofact.dev/docs/agents/a.md): a\n\n" +
      "## Optional\n\n- [Everything in one file](https://sofact.dev/llms-full.txt)\n",
  );
});

it("bundles the pages in the index's order, and fails on one that does not exist", () => {
  expect(llmsFull(PAGES)).toBe(
    "# fact\n\n- [B](b.md): b\n- [A](a.md): a\n\n---\n\n# B, see [A](a.md)\n\n---\n\n# A\n",
  );
  expect(() => llmsFull(new Map([["index.md", "[C](c.md)"]]))).toThrow("c.md");
});
