import { expect, test } from "@playwright/test";

// Signed out, the UI shows nothing but its login page: every page sends you there, and back once signed in.

const PAGES = [
  "/",
  "/projects",
  "/projects/new",
  "/runs",
  "/demo",
  "/demo/inbox",
  "/demo/tasks",
  "/demo/tasks/task%3AM1-02",
  "/demo/runs",
  "/demo/runs/1",
  "/demo/insights",
  "/demo/settings",
  "/no-such-page/at-all",
];

test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("every page sends you to the login page", async ({ page }) => {
    for (const path of PAGES) {
      await page.goto(path);
      await expect(page).toHaveURL(/\/login(\?|$)/);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in");
      await expect(page.getByRole("button", { name: /^Account menu/ })).toHaveCount(0);
    }
  });
});

test("signing out ends the session", async ({ page }) => {
  await page.goto("/demo/runs");
  await page.getByRole("button", { name: /^Account menu/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/demo/runs");
  await expect(page).toHaveURL(/\/login\?redirect=%2Fdemo%2Fruns$/);
});
