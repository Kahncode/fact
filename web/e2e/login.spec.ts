import { expect, test } from "@playwright/test";

// Signed out, the UI shows nothing but its login page and a public project's pages (`demo`, `public.spec.ts`): every
// other page sends you there, and back once signed in. `widgets` is private, `factory` the factory's own.

const PAGES = [
  "/",
  "/projects",
  "/new/project",
  "/projects/widgets",
  "/projects/widgets/onboarding",
  "/projects/factory/tasks",
  "/projects/factory/runs/1",
  "/projects/no-such-project/insights",
  "/no-such-page/at-all",
];

test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("every page sends you to the login page", async ({ page }) => {
    // One test loads every page in turn: on a busy CI runner (the dev server compiling, the other workers' scenarios
    // running) that takes most of the default 30 s, so the budget grows with the pages, as a test per page would get.
    test.setTimeout(PAGES.length * 10_000);
    for (const path of PAGES) {
      await page.goto(path);
      await expect(page).toHaveURL(/\/login(\?|$)/);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in");
      await expect(page.getByRole("button", { name: /^Account menu/ })).toHaveCount(0);
    }
  });
});

test("signing out ends the session", async ({ page }) => {
  await page.goto("/projects/demo/runs");
  await page.getByRole("button", { name: /^Account menu/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/projects/factory/runs");
  await expect(page).toHaveURL(/\/login\?redirect=%2Fprojects%2Ffactory%2Fruns$/);
});
