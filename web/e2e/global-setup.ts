import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

// Seed the template every worker's seeded API copies, and resets to before each scenario (`fixtures.ts`), once per
// run: seeding takes seconds, a copy a few milliseconds. Its folder goes once the run ends.
export default function globalSetup() {
  const folder = mkdtempSync(path.join(tmpdir(), "fact-e2e-"));
  const template = path.join(folder, "template");
  execFileSync("uv", ["run", "python", "../scripts/seeded_api.py", "--write-template", template], {
    stdio: ["ignore", "ignore", "inherit"],
    timeout: 120_000,
  });
  // the workers read it from their environment, which they inherit from here
  process.env.FACT_E2E_TEMPLATE = template;
  return () => {
    rmSync(folder, { recursive: true, force: true });
  };
}
