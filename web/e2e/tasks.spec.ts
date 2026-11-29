import { expect, test } from "@playwright/test";

// The Tasks tab against the seeded API (`scripts/seeded_api.py`), whose project `demo` takes its tasks from the fake
// GitHub's issues of `example/demo` (`scripts/seeded_github.py`), mirrored at its start: #1 ready, #2 blocked by #3 and held for a person,
// #3 planned; `demo` is paused, so the ready ones are held, and #1 shows in Next up as the queue would run it. Starting a run adds one, so this file runs after the
// others (`playwright.config.ts`).

test("All tasks lists every task with its labels, and searches fact's copy", async ({ page }) => {
  await page.goto("/demo/tasks");
  await page
    .getByRole("group", { name: "View" })
    .getByRole("button", { name: "All tasks" })
    .click();

  await expect(page).toHaveURL(/view=all/);
  const list = page.getByRole("list", { name: "Tasks" });
  await expect(page.getByRole("button", { name: "3 Open" })).toBeVisible();
  await expect(list.getByRole("listitem").filter({ hasText: "Show the tasks page" })).toContainText(
    "fact:ready",
  );
  await page.getByRole("searchbox").fill("settings");
  await expect(list.getByRole("link", { name: "Wire the settings form" })).toBeVisible();
  await expect(list.getByRole("link", { name: "Show the tasks page" })).toHaveCount(0);
  await expect(page.getByRole("note")).toContainText("open this search in the task tracker");
});

test("a seeded task's page shows the issue and starts a run of it", async ({ page }) => {
  await page.goto("/demo/tasks");
  const held = page.getByRole("table", { name: "Held: Needs a person" });
  const blocked = held.getByRole("row").filter({ hasText: "Wire the settings form" });
  await expect(blocked.getByRole("button", { name: "Run now" })).toBeDisabled();
  const next = page.getByRole("table", { name: "Next up" });

  await next.getByRole("row").filter({ hasText: "Show the tasks page" }).getByText("ready").click();

  await expect(page.getByRole("heading", { level: 1 })).toContainText("Show the tasks page");
  const description = page.getByRole("region", { name: "Description" });
  await expect(description.getByRole("strong")).toHaveText("tracker"); // the body's Markdown, rendered
  await expect(page.getByRole("link", { name: /Open in task tracker/ })).toHaveAttribute(
    "href",
    "https://github.com/example/demo/issues/1",
  );

  await page.getByRole("button", { name: "Run now" }).click();

  await expect(page).toHaveURL(/\/demo\/runs\/[^/?]+$/);
  await expect(page.getByRole("main")).toContainText("gh:example/demo#1");
  await expect(page.getByRole("main")).toContainText("queued");
});
