import { expect, test } from "@playwright/test";

// The seeded API (`scripts/seeded_api.py`) has one run waiting at gate `approve_plan-1`, a failed run and a PR
// to review; its stand-in for Temporal answers the gate as the run's worker would, which resolves the notification.
test("an open gate approved from the side pane leaves the unresolved list", async ({ page }) => {
  await page.goto("/demo/inbox");
  const filters = page.getByRole("group", { name: "Filter" });
  await expect(filters.getByRole("button", { name: "Waiting on you 3" })).toBeVisible();
  await expect(filters.getByRole("button", { name: "Failed 1" })).toBeVisible();

  await page.getByRole("button", { name: /waits for you at gate approve_plan-1/ }).click();
  const pane = page.getByRole("complementary", { name: "Notification" });
  await pane.getByLabel("Reply").fill("plan looks right");
  await pane.getByRole("button", { name: /Approve/ }).click();

  // the pane, always beside the list, opens the next item
  await expect(pane.getByRole("heading", { name: /waits for you at gate/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /waits for you at gate/ })).toHaveCount(0);
  await expect(filters.getByRole("button", { name: "Waiting on you 2" })).toBeVisible();
});
