import { expect, test } from "./fixtures";
import { PHONE, sheet } from "./phone";

// Insights on a phone against the seeded API (docs/design/patterns.md, Desktop first, good on a phone): its views behind
// one button, and a stage opening full screen in the dashboard's place, with Back.

test.use(PHONE);

test("the views switch from the one button", async ({ page }) => {
  await page.goto("/projects/demo/insights");
  await page.getByRole("button", { name: "Insights: Overview" }).click();
  await sheet(page, "Insights").getByRole("link", { name: "standard" }).click();
  await expect(page).toHaveURL(/[?&]workflow=standard$/);
  await expect(page.getByRole("button", { name: "Insights: standard" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Stages" })).toBeVisible();
});

test("a stage opens full screen, and Back returns to the dashboard, also from a link to the stage", async ({
  page,
}) => {
  const dashboard = /\/insights\?workflow=standard&version=2$/;
  await page.goto("/projects/demo/insights?workflow=standard&version=2");
  const stages = page.getByRole("table", { name: "Stages" });
  await stages.getByRole("row", { name: /^Implement/ }).click();

  const panel = page.getByRole("complementary", { name: "Stage Implement" });
  await expect(panel.getByRole("heading", { name: "Totals" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Implement");
  await expect(stages).toBeHidden();
  expect((await panel.boundingBox())?.x).toBe(0);
  const back = page.getByRole("banner").getByRole("button", { name: "Back to the dashboard" });
  const link = page.url();
  await back.click();
  await expect(panel).toBeHidden();
  await expect(stages).toBeVisible();
  await expect(page).toHaveURL(dashboard);

  // opened from a link there is no dashboard behind it in the history: Back still shows its own
  await page.goto("about:blank");
  await page.goto(link);
  await expect(panel).toBeVisible();
  await back.click();
  await expect(stages).toBeVisible();
  await expect(page).toHaveURL(dashboard);
});
