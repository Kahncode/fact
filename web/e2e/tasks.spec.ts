import { expect, test } from "./fixtures";

// The Tasks tab against the seeded API (`scripts/seeded_api.py`), whose project `demo` takes its tasks from the fake
// GitHub's issues of `example/demo` (`scripts/seeded_github.py`), mirrored at its start: #1 ready, #2 blocked by #3 and held for a person,
// #3 planned, #4 a human task, due; `demo` is paused, so the ready ones are held, and #1 shows in Next up as the queue would run it. The
// chats' four session tasks (`scripts/seeded_chats.py`) are open too.

test("All tasks lists every task in the Queue's table, and searches fact's copy", async ({
  page,
}) => {
  await page.goto("/projects/demo/tasks");
  const views = page.getByRole("navigation", { name: "Tasks" });
  await expect(views.getByRole("link", { name: "Queue" })).toHaveAttribute("aria-current", "page");
  await views.getByRole("link", { name: "All tasks" }).click();

  await expect(page).toHaveURL(/view=all/);
  await expect(views.getByRole("link", { name: "All tasks" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const table = page.getByRole("table", { name: "Open tasks" });
  await expect(page.getByRole("button", { name: "8 Open" })).toBeVisible();
  await expect(table.getByRole("row").filter({ hasText: "Show the tasks page" })).toContainText(
    "gh:example/demo#1",
  );
  await page.getByRole("searchbox").fill("settings");
  await expect(table.getByRole("row").filter({ hasText: "Wire the settings form" })).toBeVisible();
  await expect(table.getByRole("row").filter({ hasText: "Show the tasks page" })).toHaveCount(0);
  await expect(page.getByRole("note")).toContainText("open this search in the task tracker");
});

test("a seeded task's page shows the issue and starts a run of it", async ({ page }) => {
  await page.goto("/projects/demo/tasks");
  const next = page.getByRole("table", { name: "Next up" });

  await next
    .getByRole("row")
    .filter({ hasText: "Show the tasks page" })
    .getByText("feature · standard")
    .click();

  await expect(page.getByRole("heading", { level: 1 })).toContainText("Show the tasks page");
  const description = page.getByRole("region", { name: "Description" });
  await expect(description.getByRole("strong")).toHaveText("tracker"); // the body's Markdown, rendered
  await expect(
    page.getByRole("link", { name: "Open gh:example/demo#1 in the task tracker" }),
  ).toHaveAttribute("href", "https://github.com/example/demo/issues/1");

  await page.getByRole("button", { name: "Run now" }).click();
  // its form opens with the instructions field focused: Enter starts, with none
  await expect(page.getByRole("textbox", { name: "Instructions for the next run" })).toBeFocused();
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/projects\/demo\/runs\/[^/?]+$/);
  await expect(page.getByRole("main")).toContainText("gh:example/demo#1");
  await expect(page.getByRole("main")).toContainText("Queued");
});
