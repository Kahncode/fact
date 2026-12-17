import { expect, test } from "vitest";

import { prepareServer } from "@/lib/runner-setup";

test("a server of a local pool gets git LFS and no Docker", () => {
  const setup = prepareServer("fact", "local");

  expect(setup).toContain("apt-get install -y curl git nano git-lfs &&");
  expect(setup).not.toMatch(/docker/i);
  expect(setup).toContain("loginctl enable-linger fact");
});
