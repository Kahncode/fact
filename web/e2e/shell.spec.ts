import { expect, test, type Page } from "@playwright/test";

// The app shell against the seeded API (`scripts/seeded_api.py`), whose one project is `demo`.

test("the project switcher and the tabs navigate between a project's pages", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "All projects" }).click();
  await page.getByRole("menuitem", { name: "demo" }).click();

  await expect(page).toHaveURL(/\/demo$/);
  const tabs = page.getByRole("navigation", { name: "Project" });
  await expect(tabs.getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");

  for (const [tab, path] of [
    ["Inbox", "/demo/inbox"],
    ["Tasks", "/demo/tasks"],
    ["Runs", "/demo/runs"],
    ["Insights", "/demo/insights"],
    ["Settings", "/demo/settings"],
    ["Home", "/demo"],
  ] as const) {
    await tabs.getByRole("link", { name: tab, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${path}(\\?|$)`)); // the Inbox selects its first item
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(tab);
    await expect(tabs.getByRole("link", { name: tab, exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
  }
});

test("`/` focuses the search box", async ({ page }) => {
  await page.goto("/demo");
  const search = page.getByRole("combobox", { name: "Search" });
  // `keyboard.press` does not wait, so wait for the shell (and the listener it adds) to mount first.
  await expect(search).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(search).not.toBeFocused();
  await page.keyboard.press("/");
  await expect(search).toBeFocused();
});

test("Ctrl+K, a run id and Enter open the run", async ({ page, request }) => {
  const runs = await request.get("/api/v1/runs", { params: { task_key: "task:seed-loop" } });
  const [run] = (await runs.json()) as { id: string }[];
  if (!run) throw new Error("the seeded API has no run of task:seed-loop");
  await page.goto("/");
  const search = page.getByRole("combobox", { name: "Search" });
  await expect(search).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  await page.keyboard.press("Control+K");
  await expect(search).toBeFocused();
  await search.fill(run.id);
  await expect(page.getByRole("option", { name: new RegExp(`Runs\\s*${run.id}`) })).toBeVisible();
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(new RegExp(`/demo/runs/${run.id}$`));
});

test("`g r` goes to the Runs tab, `j` picks its first row and Enter opens it", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await page.keyboard.press("g");
  await page.keyboard.press("r");
  await expect(page).toHaveURL(/\/demo\/runs$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Runs");
  await expect(page.locator("[data-row-link]").first()).toBeVisible();

  await page.keyboard.press("j");
  await expect(page.locator("[data-row-link]").first()).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/demo\/runs\/[^/?]+$/);
});

test("`?` opens the shortcuts help", async ({ page }) => {
  await page.goto("/demo");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
});

// How far the page scrolls sideways (the e2e config has no DOM types, so the expression is a string).
async function overflow(page: Page) {
  return page.evaluate<number>(
    "document.documentElement.scrollWidth - document.documentElement.clientWidth",
  );
}

test("no page scrolls sideways at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of [
    "/",
    "/projects",
    "/runs",
    "/demo",
    "/demo/inbox",
    "/demo/runs",
    "/demo/settings",
  ]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    // at most 0: the page keeps its scrollbar's room (`scrollbar-gutter: stable`) whether it scrolls or not
    expect(await overflow(page), path).toBeLessThanOrEqual(0);
  }
});
