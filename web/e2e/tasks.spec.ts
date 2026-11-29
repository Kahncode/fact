import { expect, test } from "@playwright/test";

// The Tasks tab against the seeded API (`scripts/seeded_api.py`), whose project `demo` takes its tasks from the fake
// GitHub's issues of `example/demo` (`scripts/seeded_github.py`): #1 ready, #2 blocked by #3, #3 planned. Starting a
// run adds one, so this file runs after the others (`playwright.config.ts`).

test("a seeded task's page shows the issue and starts a run of it", async ({ page }) => {
  await page.goto("/demo/tasks");
  const table = page.getByRole("table", { name: "Tasks" });
  await expect(table.getByRole("row")).toHaveCount(4); // the header and three tasks
  const blocked = table.getByRole("row").filter({ hasText: "Wire the settings form" });
  await expect(blocked.getByRole("button", { name: "Run now" })).toBeDisabled();

  await table.getByRole("link", { name: "gh:example/demo#1" }).click();

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Show the tasks page");
  const description = page.getByRole("region", { name: "Description" });
  await expect(description.getByRole("strong")).toHaveText("tracker"); // the body's Markdown, rendered
  await expect(page.getByRole("region", { name: "Acceptance criteria" })).toContainText(
    "A task's page starts a run",
  );
  await expect(page.getByRole("link", { name: /Open in tracker/ })).toHaveAttribute(
    "href",
    "https://github.com/example/demo/issues/1",
  );

  await page.getByRole("button", { name: "Run now" }).click();

  await expect(page).toHaveURL(/\/demo\/runs\/[^/?]+$/);
  await expect(page.getByRole("main")).toContainText("gh:example/demo#1");
  await expect(page.getByRole("main")).toContainText("queued");
});
