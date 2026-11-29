import { describe, expect, it } from "vitest";

import { afterLogin } from "@/lib/session";

describe("the login page's way back", () => {
  it("returns to a path on this origin, never to another site", () => {
    expect(afterLogin("/demo/runs?status=failed")).toBe("/demo/runs?status=failed");
    for (const elsewhere of [
      undefined,
      "",
      "https://evil.example/",
      "//evil.example/x",
      "/\\evil.example",
      "demo",
    ]) {
      expect(afterLogin(elsewhere)).toBe("/");
    }
  });
});
