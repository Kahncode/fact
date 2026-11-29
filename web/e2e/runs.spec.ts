import { expect, test } from "@playwright/test";

// The Runs page against the seeded API (`scripts/seeded_api.py`): two failed runs, two succeeded, one running.

test("the runs list filtered to failed runs shows only those, and the filter stays in the URL", async ({
  page,
}) => {
  await page.goto("/demo/runs");
  const table = page.getByRole("table", { name: "Runs" });
  await expect(table.getByRole("row")).toHaveCount(6); // the header and five runs
  await expect(table.getByRole("row").nth(1)).toContainText("task:seed-running"); // in progress first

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
  await page.getByRole("link", { name: "All runs" }).click();
  await expect(page).toHaveURL(/\/runs$/);
  await expect(page.getByRole("table", { name: "Runs" }).getByRole("row")).toHaveCount(6);
});
