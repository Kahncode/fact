import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { type Page } from "@playwright/test";

import { test } from "./fixtures";

// What the theme scenarios (`themes.spec.ts`, `themes-runs.spec.ts`) share: the themes, the colours they expect and
// the screenshots `pnpm e2e:screens` writes.

export const THEMES = ["light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

// tokens.json: the page (`paper`), a card (`paper-raised`) and a field (`paper-sunken`), as the browser computes them
export const PAPER: Record<Theme, string> = {
  light: "rgb(240, 236, 225)",
  dark: "rgb(29, 28, 25)",
};
export const RAISED: Record<Theme, string> = {
  light: "rgb(248, 246, 239)",
  dark: "rgb(39, 38, 34)",
};
export const SUNKEN: Record<Theme, string> = {
  light: "rgb(230, 225, 211)",
  dark: "rgb(22, 21, 18)",
};
// what fills a pencil image's masks: the pencil (`ink`) and the accent (`sage`)
export const INK: Record<Theme, string> = { light: "rgb(47, 46, 43)", dark: "rgb(236, 231, 218)" };
export const SAGE: Record<Theme, string> = {
  light: "rgb(90, 117, 96)",
  dark: "rgb(134, 162, 139)",
};

export const SCREENS = Boolean(process.env.FACT_SCREENS);

/** Attaches `body` to the report as `<name>-<theme>.png` and, with FACT_SCREENS set, writes it under `e2e/.screens/`. */
export async function screenshot(name: string, theme: Theme, body: Buffer): Promise<void> {
  const file = `${name}-${theme}.png`;
  await test.info().attach(file, { body, contentType: "image/png" });
  if (SCREENS) {
    const folder = path.join(test.info().project.testDir, ".screens");
    mkdirSync(folder, { recursive: true });
    writeFileSync(path.join(folder, file), body);
  }
}

/** Starts the page with `theme` as the system's setting and System as the choice; returns the errors the page throws. */
export async function withSystemTheme(page: Page, theme: Theme): Promise<Error[]> {
  await page.emulateMedia({ colorScheme: theme });
  await page.addInitScript(() => {
    localStorage.setItem("fact-theme", "system");
  });
  const errors: Error[] = [];
  page.on("pageerror", (error) => {
    errors.push(error);
  });
  return errors;
}

export async function background(page: Page, selector: string): Promise<string> {
  return page
    .locator(selector)
    .first()
    .evaluate((element) => getComputedStyle(element).backgroundColor);
}
