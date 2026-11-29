import { expect, test } from "@playwright/test";

// The run page against the seeded API (`scripts/seeded_api.py`): `task:seed-loop` ran implement and checks twice
// (its first checks failed), then waited two days for a review.

test("a run with a loop shows every attempt on the timeline and opens its panel", async ({
  page,
}) => {
  await page.goto("/demo/runs");
  await page.getByRole("link", { name: "task:seed-loop" }).click();
  await expect(page).toHaveURL(/\/demo\/runs\/[^/?]+$/);

  const timeline = page.getByRole("region", { name: "Timeline" });
  const implement = timeline.getByRole("group", { name: "Implement" });
  const checks = timeline.getByRole("group", { name: "Checks" });
  await expect(implement.getByRole("button")).toHaveCount(2);
  await expect(checks.getByRole("button")).toHaveCount(2);
  await expect(
    timeline.getByRole("group", { name: "Wait for review" }).getByRole("button"),
  ).toHaveCount(1);

  await checks.getByRole("button", { name: /^Checks, attempt 1: .*Checks failed$/ }).click();

  await expect(page).toHaveURL(/[?&]step=/);
  const panel = page.getByRole("complementary", { name: "Step Checks" });
  const attempts = panel.getByRole("tablist", { name: "Attempts" });
  await expect(attempts.getByRole("tab")).toHaveText(["Attempt 1", "Attempt 2"]);
  await expect(panel.getByRole("tab", { name: "Attempt 1" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(panel.getByRole("tabpanel", { name: "Attempt 1" })).toContainText("Checks failed");

  await panel.getByRole("tab", { name: "Attempt 2" }).click();
  await expect(panel.getByRole("tabpanel", { name: "Attempt 2" })).toContainText("Passed");

  await page.reload(); // the open attempt is in the URL
  await expect(page.getByRole("complementary", { name: "Step Checks" })).toBeVisible();
});

test("clicking a node of the run graph opens its side panel", async ({ page }) => {
  await page.goto("/demo/runs");
  await page.getByRole("link", { name: "task:seed-loop" }).click();

  const graph = page.getByRole("region", { name: "Run graph" });
  await expect(graph.getByRole("img", { name: "Checks loops back to Implement" })).toBeAttached();
  await graph.getByRole("button", { name: /^Checks, Passed, 2 attempts/ }).click();

  await expect(page).toHaveURL(/[?&]step=/);
  const panel = page.getByRole("complementary", { name: "Step Checks" });
  await expect(panel.getByRole("tab", { name: "Attempt 2" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});
