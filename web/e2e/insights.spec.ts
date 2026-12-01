import { expect, test } from "@playwright/test";

// The Insights tab against the seeded API (`scripts/seeded_api.py`): six runs of workflow `standard`, all created
// today, one of which looped through implement and checks and one of which is running its implement step.

function insightsFrom(url: string): string | null {
  const parsed = new URL(url);
  return parsed.pathname === "/api/v1/projects/demo/insights"
    ? parsed.searchParams.get("from")
    : null;
}

test("switching the time range refetches the project's insights", async ({ page }) => {
  const first = page.waitForRequest((request) => insightsFrom(request.url()) !== null);
  await page.goto("/projects/demo/insights");
  const thirtyDays = insightsFrom((await first).url()) ?? "";
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("6");

  // Another scenario's change hints may refetch the 30 days meanwhile: wait for a request with another start.
  const next = page.waitForRequest((request) => {
    const from = insightsFrom(request.url());
    return from !== null && from !== thirtyDays;
  });
  await page.getByRole("button", { name: "7 days" }).click();
  const sevenDays = insightsFrom((await next).url()) ?? "";

  await expect(page).toHaveURL(/[?&]range=7d/);
  expect(Date.parse(sevenDays) - Date.parse(thirtyDays)).toBe(23 * 86_400_000);
  await expect(page.getByRole("button", { name: "7 days" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("6");
});

test("the workflow view draws its stages with their numbers and the versions that ran it", async ({
  page,
}) => {
  await page.goto("/projects/demo/insights");
  await page.getByRole("button", { name: "Workflow standard" }).click();

  await expect(page).toHaveURL(/[?&]workflow=standard/);
  await expect(page.getByRole("button", { name: /^Implement, .*3 attempts/ })).toBeVisible();
  const versions = page.getByRole("table", { name: "Versions" });
  await expect(versions).toContainText("v1"); // the loop run's manifest, the only one
  await expect(versions).toContainText("Current");
});
