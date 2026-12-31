import { type Locator, type Page } from "@playwright/test";

import { expect, test } from "./fixtures";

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
  const sevenDays = insightsFrom((await first).url()) ?? "";
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("6");

  // A change hint may refetch the 7 days meanwhile: wait for a request with another start.
  const next = page.waitForRequest((request) => {
    const from = insightsFrom(request.url());
    return from !== null && from !== sevenDays;
  });
  await page
    .getByRole("group", { name: "Time range" })
    .getByRole("button", { name: "30 days" })
    .click();
  const thirtyDays = insightsFrom((await next).url()) ?? "";

  await expect(page).toHaveURL(/[?&]range=30d/);
  expect(Date.parse(sevenDays) - Date.parse(thirtyDays)).toBe(23 * 86_400_000);
  await expect(
    page.getByRole("group", { name: "Time range" }).getByRole("button", { name: "30 days" }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("15");
});

test("a workflow's dashboard shows its numbers, run times, stages and versions, and a stage opens its panel", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/projects/demo/insights?range=30d");
  await page
    .getByRole("navigation", { name: "Insights" })
    .getByRole("link", { name: "standard" })
    .click();

  await expect(page).toHaveURL(/[?&]workflow=standard/);
  await expect(page.getByRole("group", { name: "Runs", exact: true })).toContainText("15");
  const chart = page.getByRole("region", { name: "How long a run takes" });
  await expect(chart.getByRole("button", { name: "Pick v1" })).toBeAttached();
  await expect(chart.getByRole("button", { name: "Pick v2" })).toBeAttached();
  await chart.getByRole("button", { name: "Total time" }).click();
  await expect(chart.getByRole("button", { name: "Total time" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  // under it, what a run costs: the version lines, and a ring on the day a run's cost is unknown
  const cost = page.getByRole("region", { name: "What a run costs" });
  await expect(cost.getByRole("button", { name: "Pick v2" })).toBeAttached();
  await expect(cost.getByRole("list", { name: "What a run costs legend" })).toContainText(
    "No cost reported",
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
  await expect(panel.getByRole("heading", { name: "Cost per run, day by day" })).toBeVisible();
  await expect(panel).toContainText("ran it more than once");
  await expect(page.getByRole("separator", { name: "Resize the stage panel" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
});

test("picking a version from a chart line filters the dashboard, and the bar goes back to every version", async ({
  page,
}) => {
  await page.goto("/projects/demo/insights?range=30d&workflow=standard");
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

/** The Runs page's total, "Showing 1–2 of 2 runs", once it has loaded. */
async function runsTotal(page: Page): Promise<number> {
  const showing = page.getByText(/^Showing \d+–\d+ of \d+ runs?$/);
  await expect(showing).toBeVisible();
  return Number(/of (\d+) run/.exec((await showing.textContent()) ?? "")?.[1]);
}

/** The count a link shows or names: its last number. */
async function countOf(link: Locator): Promise<number> {
  const text = `${(await link.getAttribute("aria-label")) ?? ""} ${(await link.textContent()) ?? ""}`;
  return Number([...text.matchAll(/\d+/g)].at(-1)?.[0]);
}

test("a tile, a chart's segment and legend entry and a stage's attempts row open Runs with the total clicked", async ({
  page,
}) => {
  await page.goto("/projects/demo/insights?range=30d");
  const tile = page.getByRole("group", { name: "Runs", exact: true }).getByRole("link");
  const runs = await countOf(tile);
  await tile.click();
  await expect(page).toHaveURL(/\/projects\/demo\/runs\?range=30d$/);
  expect(await runsTotal(page)).toBe(runs);

  await page.goBack();
  const chart = page.getByRole("region", { name: "Runs per day" });
  const segment = chart.getByRole("link", { name: /, Failed: \d+ runs$/ }).first();
  const failedOnDay = await countOf(segment);
  await segment.focus();
  await page.keyboard.press("Enter"); // the keyboard opens it as a click does
  await expect(page).toHaveURL(/[?&]bucket=failed/);
  await expect(page).toHaveURL(/[?&]day=/);
  expect(await runsTotal(page)).toBe(failedOnDay);

  await page.goBack();
  const legend = page
    .getByRole("list", { name: "Runs per day legend" })
    .getByRole("link", { name: /^Failed/ });
  const failed = await countOf(legend);
  await legend.click();
  await expect(page).not.toHaveURL(/[?&]day=/);
  expect(await runsTotal(page)).toBe(failed);

  await page.goto("/projects/demo/insights?range=30d&workflow=standard");
  await page
    .getByRole("table", { name: "Stages" })
    .getByRole("row", { name: /^Implement/ })
    .click();
  const panel = page.getByRole("complementary", { name: "Stage Implement" });
  const twice = panel.getByRole("link", { name: /^Twice/ });
  const ranTwice = await countOf(twice);
  expect(ranTwice).toBeGreaterThan(0);
  await twice.click();
  await expect(page).toHaveURL(/[?&]stage=implement/);
  expect(await runsTotal(page)).toBe(ranTwice);
});

test("a stage's panel lists the runs that failed there, each opening its run, and links to all of them", async ({
  page,
}) => {
  await page.goto("/projects/demo/insights?range=30d&workflow=standard");
  // v1's run that needed a person ended at Review, a stage the current version no longer has
  const review = page
    .getByRole("table", { name: "Not in the current version" })
    .getByRole("row", { name: /^Review/ });
  await review.click();
  const panel = page.getByRole("complementary", { name: "Stage Review" });
  await expect(panel.getByRole("heading", { name: /^Failed runs\s*1$/ })).toBeVisible();
  const table = panel.getByRole("table", { name: "Failed runs" });
  await expect(table.getByRole("row")).toHaveCount(2);
  await table.getByRole("row").nth(1).getByRole("cell").last().click(); // the row, outside its task link
  await expect(page).toHaveURL(/\/projects\/demo\/runs\/[^/?]+$/);

  await page.goBack(); // the stage is in the address: its panel is open again
  await panel.getByRole("link", { name: "View all 1 in Runs" }).click();
  await expect(page).toHaveURL(/[?&]failed_stage=review/);
  expect(await runsTotal(page)).toBe(1);
});
