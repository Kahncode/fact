import { expect, test } from "@playwright/test";

// Home against the seeded API (`scripts/seeded_api.py`): `demo` is paused and has six runs, two failed, of which
// `task:seed-running` is still running.

test("a project's Home shows its banner, what needs you, its queue and its numbers", async ({
  page,
}) => {
  await page.goto("/demo");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByRole("status").filter({ hasText: /^Paused/ })).toContainText(
    "the scheduler starts none of demo's tasks",
  );
  await expect(page.getByRole("heading", { name: /^Needs you/ })).toBeVisible();
  await expect(page.getByRole("group", { name: "Runs" })).toContainText("6");
  await expect(page.getByRole("img", { name: /^Runs per day: 6 runs over 7 days/ })).toBeVisible();
  // the seeded change set is still open: nothing merged
  await expect(
    page.getByRole("img", { name: /^PRs merged per day: 0 PRs over 7 days/ }),
  ).toBeVisible();
  await expect(page.getByRole("list", { name: "Running" })).toContainText("seed-running");
  await expect(page.getByRole("heading", { name: /^Queue/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Next up/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Recently finished/ })).toBeVisible();
});

test("Home at / shows what needs you, what runs and what finished, across projects", async ({
  page,
}) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByRole("region", { name: "What holds new runs" })).toContainText(
    "demo is paused",
  );
  await expect(page.getByRole("group", { name: "Runs" })).toContainText("6");
  await expect(page.getByRole("navigation", { name: "Projects" })).toContainText("demo");
  await expect(page.getByRole("heading", { name: /^Needs you/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Running/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Recently finished/ })).toBeVisible();
});
