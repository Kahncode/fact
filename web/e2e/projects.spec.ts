import { expect, test } from "./fixtures";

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
  await expect(page.getByText("Runs will show here.")).toBeVisible();
  await expect(page.getByText("Total cost")).toHaveCount(0);
  await expect(page.getByRole("main").getByRole("img")).toHaveCount(0);
});
