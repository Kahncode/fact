import { expect, roleCookie, test } from "./fixtures";
import { openMore, PHONE, sheet } from "./phone";
import { RAISED, THEMES, withSystemTheme } from "./theme-helpers";

// The narrow layout's frame at 390 px against the seeded API (`scripts/seeded_api.py`, its project `demo`): the
// one-row header, the bottom bar and More, Back on a detail page, a sidebar as one button, a page's actions under its
// title and the sheets they open.

test.use(PHONE);

for (const theme of THEMES) {
  test(`the header is one row of at most 60 px on Home and in a project (${theme})`, async ({
    page,
  }) => {
    await withSystemTheme(page, theme);
    for (const path of ["/", "/projects/demo"]) {
      await page.goto(path);
      const header = page.getByRole("banner");
      await expect(header.getByRole("link", { name: "fact home" })).toBeVisible();
      await expect(header.getByRole("button", { name: "Search" })).toBeVisible();
      const box = await header.boundingBox();
      expect(box?.height).toBeLessThanOrEqual(60);
      expect(await header.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe(
        RAISED[theme],
      );
    }
  });
}

test("every tab of a project is in the bottom bar or More", async ({ page }) => {
  await page.goto("/projects/demo");
  const bar = page.getByRole("navigation", { name: "Project" });
  // once the session is known: the signed-in person's bar replaces the one shown until then, and a click on it is lost
  await expect(page.getByRole("button", { name: "Account menu, Local session" })).toBeVisible();
  // Inbox and Chats have a count before their name once it has loaded
  await expect(bar.getByRole("link")).toHaveText(["Home", /^\d*Inbox$/, /^\d*Chats$/, "Tasks"]);
  const more = await openMore(page);
  await expect(more.getByRole("link")).toHaveText(["Runs", "Insights", "Improve", "Settings"]);

  await more.getByRole("link", { name: "Runs" }).click();
  await expect(page).toHaveURL(/\/projects\/demo\/runs$/);
  await expect(more).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Runs");
  await expect(bar.getByRole("button", { name: "More" })).toHaveAttribute("aria-current", "page");
});

test("a viewer's More holds the tabs a viewer sees, Settings not among them", async ({
  page,
  seededApi,
}) => {
  await page.context().clearCookies();
  await page.context().addCookies([roleCookie(seededApi, "viewer")]);
  await page.goto("/projects/vault");
  const more = await openMore(page);
  await expect(more.getByRole("link")).toHaveText(["Runs", "Insights", "Improve"]);
});

test("a sidebar is one button whose sheet switches the view, the content under it", async ({
  page,
}) => {
  await page.goto("/projects/demo/tasks");
  const views = page.getByRole("button", { name: "Tasks: Queue" });
  await expect(views).toBeVisible();
  await views.click();
  await sheet(page, "Tasks").getByRole("link", { name: "All tasks" }).click();

  await expect(page).toHaveURL(/view=all/);
  await expect(sheet(page, "Tasks")).toBeHidden();
  const picked = page.getByRole("button", { name: "Tasks: All tasks" });
  await expect(picked).toBeFocused();
  const list = page.getByRole("list", { name: "Open tasks" });
  const [button, content] = [await picked.boundingBox(), await list.boundingBox()];
  expect(content?.y).toBeGreaterThan((button?.y ?? 0) + (button?.height ?? 0));
});

test("a task's page: Back returns to the list as it was", async ({ page }) => {
  await page.goto("/projects/demo/tasks?view=all");
  await page
    .getByRole("list", { name: "Open tasks" })
    .getByRole("listitem")
    .filter({ hasText: "Show the tasks page" })
    .getByText("Show the tasks page")
    .click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Show the tasks page");
  const header = page.getByRole("banner");
  await expect(header.getByRole("link", { name: "fact home" })).toHaveCount(0);

  await header.getByRole("button", { name: "Back to Tasks" }).click();
  await expect(page).toHaveURL(/\/projects\/demo\/tasks\?view=all$/);
  await expect(page.getByRole("list", { name: "Open tasks" })).toBeVisible();
});

test("a task's title takes the width, its main action and `⋯` under it", async ({ page }) => {
  await page.goto("/projects/demo/tasks?view=all");
  await page.getByRole("list", { name: "Open tasks" }).getByText("Show the tasks page").click();
  const title = page.getByRole("heading", { level: 1 });
  await expect(title).toContainText("Show the tasks page");
  const runNow = page.getByRole("button", { name: "Run now" });
  const [heading, main] = [await title.boundingBox(), await runNow.boundingBox()];
  expect(heading?.width).toBeGreaterThan(300);
  expect(main?.y).toBeGreaterThan((heading?.y ?? 0) + (heading?.height ?? 0));

  await page.getByRole("button", { name: "More actions" }).click();
  const others = sheet(page, "More actions");
  await others.getByRole("button", { name: "Drop" }).click();
  await expect(others).toBeHidden();
  await expect(page.getByRole("form", { name: "Drop task" })).toBeVisible();
});

test("the version is in the avatar's menu and floats over nothing", async ({ page }) => {
  await page.goto("/projects/demo");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByLabel("fact version")).toHaveCount(0);
  await page.getByRole("button", { name: /^Account menu/ }).click();
  await expect(sheet(page, "Account").getByLabel("fact version")).toHaveText(/^fact \S+ · \S+/);
});

test("a sheet closes with Escape and a tap outside, the focus back on what opened it", async ({
  page,
}) => {
  await page.goto("/projects/demo");
  const avatar = page.getByRole("button", { name: /^Account menu/ });
  await avatar.click();
  await expect(sheet(page, "Account")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(sheet(page, "Account")).toBeHidden();
  await expect(avatar).toBeFocused();

  await avatar.click();
  await expect(sheet(page, "Account")).toBeVisible();
  await page.mouse.click(195, 20); // the backdrop, over the header
  await expect(sheet(page, "Account")).toBeHidden();
  await expect(avatar).toBeFocused();
});
