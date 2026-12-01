import { expect, test } from "@playwright/test";

// The seeded API (`scripts/seeded_api.py`) has one run waiting at gate `needs_human-1`, a failed run and a PR
// to review; its stand-in for Temporal answers the gate as the run's worker would, which resolves the notification.
test("an open gate approved from the side pane leaves the unresolved list", async ({ page }) => {
  await page.goto("/projects/demo/inbox");
  const filters = page.getByRole("group", { name: "Filter" });
  await expect(filters.getByRole("button", { name: "Needs you 3" })).toBeVisible();

  // one row per task: what it needs under its title
  await page.getByRole("button", { name: /The agent asks: Approve to go on/ }).click();
  const pane = page.getByRole("complementary", { name: "Notification" });
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("needs_human");
  await pane.getByLabel("Reply").fill("plan looks right");
  await pane.getByRole("button", { name: /Approve/ }).click();

  // the pane, always beside the list, opens the next item
  await expect(pane.getByRole("heading", { name: /waits for you at gate/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /The agent asks/ })).toHaveCount(0);
  await expect(filters.getByRole("button", { name: "Needs you 2" })).toBeVisible();
});

test("the pane is one card that scrolls inside itself, beside the list", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/projects/demo/inbox");
  await page.getByRole("button", { name: /Run failed: Checks failed/ }).click();

  const pane = page.getByRole("complementary", { name: "Notification" });
  // a failed run only informs: the pane says what happened and shows the task, with no Needs you card
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("failed");
  await expect(pane.getByRole("region", { name: "Task" })).toBeVisible();
  const box = await pane.boundingBox();
  expect(box && box.y + box.height).toBeLessThanOrEqual(720); // never cropped by the window
});
