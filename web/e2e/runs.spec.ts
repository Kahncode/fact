import { expect, test } from "./fixtures";
import { expectNoSidewaysScroll, openFilters, PHONE } from "./phone";

// The Runs page against the seeded API (`scripts/seeded_api.py`): two failed runs, two succeeded, two running, and
// nine finished runs of the workflow's history (`scripts/seeded_history.py`), none failed, and the chats' four planning
// runs (`scripts/seeded_chats.py`), three going and a draft, on older days, and the Improve tab's dry runs four months
// back (`scripts/seeded_improve.py`): twelve benchmark runs, one failed, a scoring run and an experiment's
// built-in analysis.

test("the runs list filtered to failed runs shows only those, and the filter stays in the URL", async ({
  page,
}) => {
  await page.goto("/projects/demo/runs");
  const table = page.getByRole("table", { name: "Runs" });
  await expect(table.getByRole("row")).toHaveCount(34); // the header and thirty-three runs
  await expect(table.getByRole("row").nth(1)).toContainText("task:seed-live"); // in progress first, newest first

  await page.getByLabel("Outcome").selectOption("failed");

  await expect(page).toHaveURL(/[?&]outcome=failed/);
  await expect(table.getByRole("row")).toHaveCount(4);
  await expect(table).toContainText("task:seed-failed");
  await expect(table).toContainText("task:seed-failed-again");
  await expect(table).not.toContainText("task:seed-passed");

  await page.reload();
  await expect(page.getByLabel("Outcome")).toHaveValue("failed");
  await expect(table.getByRole("row")).toHaveCount(4);
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("a run is an item: a tap opens the run, its task's key the task", async ({ page }) => {
    await page.goto("/projects/demo/runs");
    const list = page.getByRole("list", { name: "Runs", exact: true });
    await expectNoSidewaysScroll(page, list);
    await expect(list.getByRole("listitem")).toHaveCount(33);
    const failed = list.locator("li[data-run]").filter({ hasText: "Failed" }).first();

    await failed.getByText("Failed", { exact: true }).tap();
    await expect(page).toHaveURL(/\/projects\/demo\/runs\/[^/?]+$/);

    await page.goBack();
    await list
      .getByRole("link", { name: /^#\d+$/ })
      .first()
      .tap();
    await expect(page).toHaveURL(/\/projects\/demo\/tasks\/gh/);
  });

  test("the sheet filters and orders the runs, and what Insights set keeps its own chips", async ({
    page,
  }) => {
    await page.goto("/projects/demo/runs");
    const items = page.getByRole("list", { name: "Runs", exact: true }).getByRole("listitem");
    const filters = await openFilters(page);
    await filters.getByLabel("Outcome").selectOption("failed");
    await expect(page).toHaveURL(/[?&]outcome=failed/);
    await filters.getByLabel("Order").selectOption("cost");
    await expect(page).toHaveURL(/[?&]sort=cost/);
    await filters.getByRole("button", { name: "Show results" }).click();
    await expect(items).toHaveCount(3);
    const insights = page.getByRole("group", { name: "From Insights" });
    await expect(insights).toHaveCount(0); // the order was picked here

    await page.goto("/projects/demo/runs?range=30d&outcome=failed");
    await expect(insights.getByRole("button", { name: /^Remove Range/ })).toBeVisible();
    await page.getByRole("button", { name: "Remove Outcome: failed" }).click();
    await expect(page).toHaveURL(/runs\?range=30d$/);
    await expect(insights).toBeVisible();
  });
});
