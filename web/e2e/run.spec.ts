import { expect, test } from "@playwright/test";

// The run page against the seeded API (`scripts/seeded_api.py`): `task:seed-loop` ran implement and checks twice
// (its first checks failed), then waited two days for a review. A click on its row in the runs list opens it.

test("a run with a loop lists every attempt in its steps table, a row opening its panel", async ({
  page,
}) => {
  await page.goto("/demo/runs");
  await page.getByRole("row").filter({ hasText: "task:seed-loop" }).getByText("Succeeded").click();
  await expect(page).toHaveURL(/\/demo\/runs\/[^/?]+$/);

  const steps = page.getByRole("table", { name: "Steps" });
  await expect(steps.getByRole("row")).toHaveCount(6); // the header and five attempts
  await steps.getByRole("row").filter({ hasText: "Checks failed" }).click();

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
  await page.getByRole("row").filter({ hasText: "task:seed-loop" }).getByText("Succeeded").click();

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
