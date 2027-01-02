import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { PHONE, sheet } from "./phone";
import { THEMES, withSystemTheme } from "./theme-helpers";

// The seeded API (`scripts/seeded_api.py`) has one run waiting at gate `needs_human-1`, a failed run, a PR
// to review and a task a run filed; its stand-in for Temporal answers the gate as the run's worker would, which resolves the notification.
test("an agent's question answered from the side pane leaves the unresolved list", async ({
  page,
}) => {
  await page.goto("/projects/demo/inbox");
  // a project's Inbox tab has its filters in the left sidebar, under Show
  const filters = page
    .getByRole("navigation", { name: "Inbox" })
    .getByRole("group", { name: "Show" });
  const all = filters.getByRole("button", { name: /^All \d+$/ });
  const count = async () => Number(/\d+/.exec((await all.textContent()) ?? "")?.[0]);
  await expect(all).toBeVisible();
  const before = await count();

  // one row per task: its notification type and what it needs under its title
  await page.getByRole("button", { name: /Needs instruction · implement asks/ }).click();
  const pane = page.getByRole("complementary", { name: "Inbox item", exact: true });
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("needs_human");
  await expect(pane.getByRole("region", { name: "Needs you" })).toContainText(
    "Needs instruction. The agent has a question.",
  );
  await pane.getByLabel("Your answer").fill("the name first");
  await pane.getByRole("button", { name: /Answer/ }).click();

  // the pane, always beside the list, opens the next item once the answer's refetches settle
  await expect(pane.getByRole("heading", { name: /needs your answer/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /implement asks/ })).toHaveCount(0);
  await expect.poll(count).toBeLessThan(before);
});

test("the pane is one card that scrolls inside itself, beside the list", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/projects/demo/inbox");
  await page.getByRole("button", { name: /Run failed · Checks failed/ }).click();

  const pane = page.getByRole("complementary", { name: "Inbox item", exact: true });
  // a failed run only informs: the pane shows what failed and links to the run
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("Checks failed");
  // never cropped by the window. Polled: reading the failed run takes it out of the inbox and the pane opens the next
  // item, so for a moment there may be no pane to measure (`boundingBox` is null) or one not yet sized to the window.
  await expect
    .poll(async () => {
      const box = await pane.boundingBox();
      return box ? box.y + box.height : Number.POSITIVE_INFINITY;
    })
    .toBeLessThanOrEqual(720);
});

test("a list shorter than the sidebar starts right under the title when nothing is open", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/projects/demo/inbox");
  // no seeded item is a warning: the filter leaves one quiet line, and no item to open
  const sidebar = page.getByRole("navigation", { name: "Inbox" });
  await sidebar.getByRole("button", { name: /^Warnings 0$/ }).click();
  await expect(page.getByText("No warnings")).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Inbox item" })).toHaveCount(0);

  const list = page.getByRole("region", { name: "Inbox items" });
  await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
  await expect(list).toBeVisible();
  // read both at once: a banner with its own read may arrive between two reads and move the page
  const gap = await list.evaluate((region) => {
    const title = document.querySelector("h1");
    if (!title) throw new Error("the title is not shown");
    return region.getBoundingClientRect().top - title.getBoundingClientRect().bottom;
  });
  expect(gap).toBeLessThan(40);
});

test("the gate's item shows its task in the pane", async ({ page }) => {
  await page.goto("/projects/demo/inbox");
  await page.getByRole("button", { name: /Needs instruction · implement asks/ }).click();

  const task = page
    .getByRole("complementary", { name: "Inbox item" })
    .getByRole("region", { name: "Task" });
  // the run waiting at the gate is of `gh:example/demo#2`, which the mirror holds
  await expect(task.getByRole("heading", { name: "Wire the settings form" })).toBeVisible();
  await expect(task.getByText(/^Loading\b/)).toHaveCount(0);
});

test("the header's inbox icon opens Home's Inbox from a project: every project's items, each naming its own", async ({
  page,
}) => {
  await page.goto("/projects/demo/tasks");
  await page
    .getByRole("banner")
    .getByRole("link", { name: /^Notifications/ })
    .click();

  await expect(page).toHaveURL(/\/inbox(\?item=\d+)?$/);
  await expect(page.getByRole("navigation", { name: "Inbox" })).toBeVisible();
  const row = page.getByRole("button", { name: /Needs instruction · implement asks/ });
  await expect(row).toContainText("demo");
  await expect(page.getByRole("complementary", { name: "Inbox item" })).toBeVisible();
});

test.describe("at 390 px", () => {
  test.use(PHONE);

  const item = (page: Page) => page.getByRole("region", { name: "Inbox item", exact: true });
  const sideways = (page: Page) =>
    page.evaluate<number>(
      "document.documentElement.scrollWidth - document.documentElement.clientWidth",
    );

  for (const path of ["/inbox", "/projects/demo/inbox"]) {
    test(`${path} shows its list alone, an item in its place, and Back the list`, async ({
      page,
    }) => {
      await page.goto(path);
      const list = page.getByRole("region", { name: "Inbox items" });
      const row = list.getByRole("button", { name: /implement asks/ });
      const box = await row.boundingBox();
      expect(box?.width).toBeGreaterThan(340);
      await expect(item(page)).toHaveCount(0);
      expect(new URL(page.url()).search).toBe("");

      // the filters are the shared sidebar's one button and its sheet
      await page.getByRole("button", { name: "Inbox: All" }).click();
      await sheet(page, "Inbox")
        .getByRole("button", { name: /^Needs instruction/ })
        .click();
      await expect(page.getByRole("button", { name: "Inbox: Needs instruction" })).toBeVisible();

      await row.click();
      await expect(item(page).getByRole("heading", { level: 1 })).toHaveText(
        "Wire the settings form",
      );
      await expect(list).toHaveCount(0);
      const links = item(page).getByRole("list", { name: "Task, run and pull requests" });
      await expect(links.getByRole("link", { name: "demo#2", exact: true })).toBeVisible();
      await page.getByRole("banner").getByRole("button", { name: "Back to Inbox" }).click();
      // the list as it was, its filter kept (the URL holds it), and nothing opens again
      await expect(page.getByRole("button", { name: "Inbox: Needs instruction" })).toBeVisible();
      await expect(row).toBeVisible();
      expect(new URL(page.url()).search).toBe("?filter=instruction");
    });
  }

  test("the list comes back where it was, an item opens at its top", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 420 });
    await page.goto("/inbox");
    const items = page.getByRole("region", { name: "Inbox items" });
    // the list whole: the tasks' titles and priorities, which order it, are read
    await expect(items.getByRole("button").first()).toContainText("Wire the settings form");
    const row = items.getByRole("button").last();
    await row.scrollIntoViewIfNeeded();
    const at = await page.evaluate(() => window.scrollY);
    expect(at).toBeGreaterThan(0);
    await row.click();
    await expect(item(page)).toBeVisible();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
    await page.goBack();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(at - 100);
  });

  for (const theme of THEMES) {
    test(`a question is answered with every action in reach (${theme})`, async ({ page }) => {
      await withSystemTheme(page, theme);
      await page.goto("/inbox");
      await page.getByRole("button", { name: /implement asks/ }).click();
      const card = item(page).getByRole("region", { name: "Needs you" });
      await expect(card).toBeVisible();
      expect(await sideways(page)).toBeLessThanOrEqual(0);

      await expect(card.getByRole("button", { name: "Chat", exact: true })).toBeInViewport();
      await card.getByRole("button", { name: "More actions" }).click();
      await expect(sheet(page, "More actions").getByRole("button", { name: "Stop" })).toBeVisible();
      await page.keyboard.press("Escape");
      await card.getByLabel("Your answer").fill("the name first");
      await card.getByRole("button", { name: "Answer" }).click();
      // the next item, not the list
      await expect(page.getByRole("heading", { name: "Wire the settings form" })).toHaveCount(0);
      await expect(item(page).getByRole("heading", { level: 1 })).toBeVisible();
      expect(await sideways(page)).toBeLessThanOrEqual(0);
    });
  }
});
