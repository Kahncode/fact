import { expect, test } from "@playwright/test";

// The Insights tab against the seeded API (`scripts/seeded_api.py`): six runs of workflow `standard` created today, one
// of which looped through implement and checks and one of which is running its implement step, and nine finished runs
// from 20 to 8 days ago over two versions (`scripts/seeded_history.py`): v1 with Review, v2 with Checks instead.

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
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("15");

  // Another scenario's change hints may refetch the 30 days meanwhile: wait for a request with another start.
  const next = page.waitForRequest((request) => {
    const from = insightsFrom(request.url());
    return from !== null && from !== thirtyDays;
  });
  await page
    .getByRole("group", { name: "Time range" })
    .getByRole("button", { name: "7 days" })
    .click();
  const sevenDays = insightsFrom((await next).url()) ?? "";

  await expect(page).toHaveURL(/[?&]range=7d/);
  expect(Date.parse(sevenDays) - Date.parse(thirtyDays)).toBe(23 * 86_400_000);
  await expect(
    page.getByRole("group", { name: "Time range" }).getByRole("button", { name: "7 days" }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("6");
});

test("a workflow's dashboard shows its numbers, run times, stages and versions, and a stage opens its panel", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/projects/demo/insights");
  await page
    .getByRole("navigation", { name: "Insights" })
    .getByRole("link", { name: "standard" })
    .click();

  await expect(page).toHaveURL(/[?&]workflow=standard/);
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("15");
  const chart = page.getByRole("region", { name: "How long a run takes" });
  await expect(chart.getByRole("button", { name: "Pick v1" })).toBeAttached();
  await expect(chart.getByRole("button", { name: "Pick v2" })).toBeAttached();
  await chart.getByRole("button", { name: "Machine time" }).click();
  await expect(chart.getByRole("button", { name: "Machine time" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  await expect(
    page.getByRole("button", { name: /^Implement, .* per run, .* attempts per run/ }),
  ).toBeVisible();
  const stages = page.getByRole("table", { name: "Stages" });
  await expect(stages.getByRole("row", { name: /^Checks/ })).toContainText("new in v2");
  await expect(page.getByRole("table", { name: "Not in the current version" })).toContainText(
    "Review",
  );
  const versions = page.getByRole("table", { name: "Versions" });
  await expect(versions.getByRole("row", { name: /^v2/ })).toContainText("Current");
  await expect(versions.getByRole("row", { name: /^v2/ })).toContainText("Added Checks");

  // a stage opens its panel in the split view; Escape closes it
  await stages.getByRole("row", { name: /^Implement/ }).click();
  const panel = page.getByRole("complementary", { name: "Stage Implement" });
  await expect(panel.getByRole("heading", { name: "Time per run, day by day" })).toBeVisible();
  await expect(panel).toContainText("ran it more than once");
  await expect(page.getByRole("separator", { name: "Resize the stage panel" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
});

test("picking a version from a chart line filters the dashboard, and the bar goes back to every version", async ({
  page,
}) => {
  await page.goto("/projects/demo/insights?workflow=standard");
  const chart = page.getByRole("region", { name: "How long a run takes" });
  await chart.getByRole("button", { name: "Pick v1" }).click();

  await expect(page).toHaveURL(/[?&]version=1/);
  const bar = page.getByRole("region", { name: "Workflow version" });
  await expect(bar).toContainText("4 runs");
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("4");
  // the graph and the table are v1's: Review is a stage of it, Checks is not
  await expect(page.getByRole("table", { name: "Stages" })).toContainText("Review");
  await expect(page.getByRole("table", { name: "Stages" })).not.toContainText("Checks");

  await bar.getByRole("button", { name: "Show every version" }).click();
  await expect(page).not.toHaveURL(/[?&]version=/);
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("15");
});
