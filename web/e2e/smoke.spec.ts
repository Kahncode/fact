import { expect, test } from "@playwright/test";

// The seeded API's runs (`scripts/seeded_api.py`) reach the page through the proxy and the typed client.
test("the home page lists the seeded runs", async ({ page }) => {
  await page.goto("/");

  const runs = page.getByRole("list", { name: "Recent runs" });
  await expect(runs.getByRole("listitem")).toHaveCount(5);
  await expect(runs).toContainText("task:seed-running");
  await expect(runs).toContainText("failed");
});
