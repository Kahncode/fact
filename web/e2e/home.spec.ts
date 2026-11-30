import { expect, test } from "@playwright/test";

// Home against the seeded API (`scripts/seeded_api.py`): `demo` is paused and has six runs, two failed, of which
// `task:seed-running` is still running.

test("a project's Home shows its banner, inbox, numbers and running runs", async ({ page }) => {
  await page.goto("/demo");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByRole("status").filter({ hasText: /^Paused/ })).toContainText(
    "the scheduler starts none of demo's tasks",
  );
  await expect(page.getByRole("heading", { name: /^Waiting on you/ })).toBeVisible();
  await expect(page.getByRole("group", { name: "Runs" })).toContainText("6");
  await expect(page.getByRole("img", { name: /^Runs per day: 6 runs over 7 days/ })).toBeVisible();
  // the seeded change set is still open: nothing merged
  await expect(
    page.getByRole("img", { name: /^PRs merged per day: 0 PRs over 7 days/ }),
  ).toBeVisible();
  await expect(page.getByRole("table", { name: "Running now" })).toContainText("task:seed-running");
  await expect(page.getByRole("heading", { name: "Up next" })).toBeVisible();
});

test("Home at / shows the same across projects", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByRole("region", { name: "What holds new runs" })).toContainText(
    "demo is paused",
  );
  await expect(page.getByRole("group", { name: "Runs" })).toContainText("6");
  const running = page.getByRole("table", { name: "Running now" });
  await expect(running).toContainText("task:seed-running");
  await expect(running).toContainText("demo"); // the project under each task
});
