import { expect, test } from "./fixtures";
import { expectNoSidewaysScroll, openFilters, PHONE } from "./phone";

// The Tasks tab against the seeded API (`scripts/seeded_api.py`), whose project `demo` takes its tasks from the fake
// GitHub's issues of `example/demo` (`scripts/seeded_github.py`), mirrored at its start: #1 ready, #2 blocked by #3 and held for a person,
// #3 planned, #4 a human task, due, #5 done; `demo` is paused, so the ready ones are held, and #1 shows in Next up as the queue would run it. The
// chats' four session tasks (`scripts/seeded_chats.py`) and the live run's task (`scripts/seeded_live.py`) are open too.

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
  await expect(page.getByRole("button", { name: "9 Open" })).toBeVisible();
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

test.describe("on a phone", () => {
  test.use(PHONE);

  test("the Queue and All tasks list their tasks as items: the whole title, then one line without the type", async ({
    page,
  }) => {
    const item = (list: string) =>
      page.getByRole("list", { name: list }).getByRole("listitem").first();

    await page.goto("/projects/demo/tasks");
    await expectNoSidewaysScroll(page, page.getByRole("list", { name: "Next up" }));
    const next = item("Next up");
    await expect(next).toContainText("Show the tasks page");
    await expect(next).toContainText(/Ready.*#1.*medium/);
    await expect(next).not.toContainText("feature");
    await expect(page.getByRole("button", { name: /^Filters/ })).toHaveCount(0); // the Queue has none

    // Finished and Scheduled, which the seed leaves empty, are in `tasks-lists.narrow.test.tsx`
    await page.goto("/projects/demo/tasks?view=all");
    await expectNoSidewaysScroll(page, page.getByRole("list", { name: "Open tasks" }));
    await expect(page.getByRole("table")).toHaveCount(0);
  });

  test("the filters and the order are in one sheet, in the URL, and a chip removes one", async ({
    page,
  }) => {
    await page.goto("/projects/demo/tasks?view=all");
    const list = page.getByRole("list", { name: "Open tasks" });
    const planned = list.getByRole("listitem").filter({ hasText: "Show the tasks page" });
    await expect(planned).toBeVisible();

    const filters = await openFilters(page);
    await filters.getByLabel("Status").selectOption("needs_you");
    await expect(page).toHaveURL(/[?&]state=needs_you/);
    await filters.getByLabel("Order").selectOption("title");
    await expect(page).toHaveURL(/[?&]sort=title/);
    await filters.getByRole("button", { name: "Show results" }).click();

    await expect(filters).toBeHidden();
    await expect(page.getByRole("button", { name: "Filters 1" })).toBeFocused();
    await expect(planned).toHaveCount(0);

    await page.getByRole("button", { name: "Remove Status: Needs you" }).click();
    await expect(page).not.toHaveURL(/state=/);
    await expect(planned).toBeVisible();
    await expect(page.getByRole("button", { name: "Filters", exact: true })).toBeVisible();
  });

  test("a tap on an item opens the task, whose page ends with its fields, still editable", async ({
    page,
  }) => {
    await page.goto("/projects/demo/tasks?view=all");
    const item = page
      .getByRole("list", { name: "Open tasks" })
      .getByRole("listitem")
      .filter({ hasText: "Show the tasks page" });
    await item.getByText("#1", { exact: true }).tap(); // its key: no link of its own

    await expect(page.getByRole("heading", { level: 1 })).toContainText("Show the tasks page");
    const top = async (name: string) =>
      (await page.getByRole("heading", { name, exact: false }).first().boundingBox())?.y ?? 0;
    const priority = page.getByRole("combobox", { name: "Priority" });
    await expect(priority).toBeEnabled();
    const [description, runs, details] = [
      await top("Description"),
      await top("Runs"),
      await top("Details"),
    ];
    expect(description).toBeLessThan(runs);
    expect(runs).toBeLessThan(details);

    const stored = page.waitForResponse((response) => response.request().method() === "PATCH");
    await priority.selectOption("high");
    expect(await (await stored).json()).toMatchObject({ priority: "high" });
    await expect(priority).toBeEnabled(); // off until the page read the task again: no longer its optimistic value
    await expect(priority).toHaveValue("high");
    await page.reload(); // and what the API stored
    await expect(priority).toHaveValue("high");
  });
});
