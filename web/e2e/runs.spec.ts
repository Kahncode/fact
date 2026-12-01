import { expect, test } from "@playwright/test";

// The Runs page against the seeded API (`scripts/seeded_api.py`): two failed runs, two succeeded, two running, and
// nine finished runs of the workflow's history (`scripts/seeded_history.py`), none failed.

test("the runs list filtered to failed runs shows only those, and the filter stays in the URL", async ({
  page,
}) => {
  await page.goto("/projects/demo/runs");
  const table = page.getByRole("table", { name: "Runs" });
  await expect(table.getByRole("row")).toHaveCount(16); // the header and fifteen runs
  await expect(table.getByRole("row").nth(1)).toContainText("task:seed-live"); // in progress first, newest first

  await page.getByLabel("Outcome").selectOption("failed");

  await expect(page).toHaveURL(/[?&]outcome=failed/);
  await expect(table.getByRole("row")).toHaveCount(3);
  await expect(table).toContainText("task:seed-failed");
  await expect(table).toContainText("task:seed-failed-again");
  await expect(table).not.toContainText("task:seed-passed");

  await page.reload();
  await expect(page.getByLabel("Outcome")).toHaveValue("failed");
  await expect(table.getByRole("row")).toHaveCount(3);
});

test("every project's runs are at /runs", async ({ page }) => {
  await page.goto("/");
  // `keyboard.press` does not wait, so wait for the shell (and the listener it adds) to mount first.
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await page.keyboard.press("g");
  await page.keyboard.press("r");
  await expect(page).toHaveURL(/\/runs$/);
  // demo's runs and the onboarding run of `widgets`, in `factory` (`seeded_onboarding.py`), with the header row
  await expect(page.getByRole("table", { name: "Runs" }).getByRole("row")).toHaveCount(17);
});
