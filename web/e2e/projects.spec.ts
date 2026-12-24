import { expect, test } from "./fixtures";
import { expectNoSidewaysScroll, openFilters, PHONE } from "./phone";

// Projects and New project against the seeded API (`scripts/seeded_api.py`): `demo` has six runs, two failed, `widgets`
// is onboarding and `empty` has nothing in it; its fake GitHub App also reaches `example/shop` and `example/no-config`.
// The API registers the factory project, `_factory`, itself; `vault` is listed only to its own people (`roles.spec.ts`).
// Creating a project is in `new-project.spec.ts`.

test("the projects list shows each project's state and numbers of the last 7 days", async ({
  page,
}) => {
  await page.goto("/projects");

  const demo = page.getByRole("row", { name: /demo/ });
  await expect(demo).toContainText("Paused");
  // the seeded runs: two of the six failed, the change set is still open
  await expect(demo.getByRole("cell").nth(5)).toHaveText("2");
  await expect(page.getByRole("button", { name: /^Paused/ })).toContainText("1");
  await expect(page.getByRole("row", { name: /_factory/ })).toContainText("Active");
  await expect(page.getByRole("row", { name: /widgets/ })).toContainText("Onboarding");
  await expect(page.getByRole("row", { name: /empty/ })).toContainText("Active");
  await expect(page.getByRole("row", { name: /vault/ })).toHaveCount(0);
});

test("a project with nothing in it shows each tab's empty state", async ({ page }) => {
  await page.goto("/projects/empty/tasks");
  await expect(page.getByText("No open tasks")).toBeVisible();

  await page.goto("/projects/empty/runs");
  await expect(page.getByText("No runs yet")).toBeVisible();

  // active and running nothing, it is idle: its Inbox has only the row that opens its queue
  await page.goto("/projects/empty/inbox");
  const idle = page.getByRole("list", { name: "Idle projects" });
  await expect(idle.getByRole("link", { name: /Nothing is running/ })).toBeVisible();
  await expect(page.getByRole("list", { name: "Items" })).toHaveCount(0);

  // no run in the range: Insights' overview shows its empty state in place of the charts
  await page.goto("/projects/empty/insights");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/Insights/);
  await expect(page.getByText("No runs in this range")).toBeVisible();
  await expect(page.getByText("A quiet stretch.")).toBeVisible();
  await expect(page.getByText("Total cost")).toHaveCount(0);
  await expect(page.getByRole("main").getByRole("img")).toHaveCount(0);
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("the projects are items, filtered and ordered from the sheet, in the URL", async ({
    page,
  }) => {
    await page.goto("/projects");
    const list = page.getByRole("list", { name: "Projects", exact: true });
    await expectNoSidewaysScroll(page, list);
    const items = list.getByRole("listitem");
    await expect(items.filter({ hasText: "demo" })).toContainText(/Paused.*need you.*2 failed/);

    const filters = await openFilters(page);
    await filters.getByLabel("Order").selectOption("name");
    await expect(page).toHaveURL(/[?&]sort=name/);
    await filters.getByLabel("State").selectOption("paused");
    await expect(page).toHaveURL(/[?&]state=paused/);
    await filters.getByRole("button", { name: "Show results" }).click();
    await expect(items).toHaveCount(1);
    await page.getByRole("button", { name: "Remove State: Paused" }).click();
    await expect(items.filter({ hasText: "empty" })).toBeVisible();

    await items.filter({ hasText: "demo" }).getByText("Paused").tap();
    await expect(page).toHaveURL(/\/projects\/demo$/);
  });
});
