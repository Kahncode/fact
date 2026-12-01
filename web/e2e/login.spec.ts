import { expect, test } from "@playwright/test";

// Signed out, the UI shows nothing but its login page: every page sends you there, and back once signed in.

const PAGES = [
  "/",
  "/projects",
  "/new/project",
  "/runs",
  "/projects/demo",
  "/projects/demo/inbox",
  "/projects/demo/tasks",
  "/projects/demo/tasks/task%3AM1-02",
  "/projects/demo/runs",
  "/projects/demo/runs/1",
  "/projects/demo/insights",
  "/projects/demo/settings",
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
  await page.goto("/projects/demo/runs");
  await expect(page).toHaveURL(/\/login\?redirect=%2Fprojects%2Fdemo%2Fruns$/);
});
