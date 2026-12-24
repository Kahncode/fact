// `pnpm e2e:screens`: runs `themes.spec.ts` and `themes-runs.spec.ts` with FACT_SCREENS set, so each page's
// screenshot in both themes lands in `e2e/.screens/`. Setting the variable here keeps the script free of shell syntax.
import { spawnSync } from "node:child_process";
import { rmSync } from "node:fs";
import path from "node:path";

// a fresh folder: no screenshot left over from a page the spec no longer visits
rmSync(path.join(import.meta.dirname, ".screens"), { recursive: true, force: true });
const { status } = spawnSync(
  "pnpm",
  [
    "exec",
    "playwright",
    "test",
    "e2e/themes.spec.ts",
    "e2e/themes-runs.spec.ts",
    "e2e/widths.spec.ts",
    ...process.argv.slice(2),
  ],
  {
    cwd: path.dirname(import.meta.dirname),
    env: { ...process.env, FACT_SCREENS: "1" },
    stdio: "inherit",
    // pnpm is a .cmd on Windows, which only a shell runs
    shell: process.platform === "win32",
  },
);
process.exit(status ?? 1);
