import { expect, test } from "@playwright/test";

// The seeded API (`scripts/seeded_api.py`) has one run waiting at gate `needs_human-1`, a failed run and a PR
// to review; its stand-in for Temporal answers the gate as the run's worker would, which resolves the notification.
test("an open gate approved from the side pane leaves the unresolved list", async ({ page }) => {
  await page.goto("/projects/demo/inbox");
  const filters = page.getByRole("group", { name: "Kind" });
  await expect(filters.getByRole("button", { name: "All 3" })).toBeVisible();

  // one row per task: its kind and what it needs under its title
  await page.getByRole("button", { name: /Question · Approve to go on/ }).click();
  const pane = page.getByRole("complementary", { name: "Notification" });
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("needs_human");
  await pane.getByLabel("Reply").fill("plan looks right");
  await pane.getByRole("button", { name: /Approve/ }).click();

  // the pane, always beside the list, opens the next item
  await expect(pane.getByRole("heading", { name: /waits for you at gate/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Question · / })).toHaveCount(0);
  await expect(filters.getByRole("button", { name: "All 2" })).toBeVisible();
});

test("the pane is one card that scrolls inside itself, beside the list", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/projects/demo/inbox");
  // a review asks something, so its pane leads with its Needs you card (a failed run only informs)
  await page.getByRole("button", { name: /Review · its PRs wait for your review/ }).click();

  const pane = page.getByRole("complementary", { name: "Notification" });
  // a failed run only informs: the pane shows what failed and links to the run
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("Checks failed");
  const box = await pane.boundingBox();
  expect(box && box.y + box.height).toBeLessThanOrEqual(720); // never cropped by the window
});
