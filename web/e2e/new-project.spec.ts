import { expect, test } from "./fixtures";

// New project against the seeded API (`scripts/seeded_api.py`), whose fake GitHub App reaches `example/shop` (which has a
// `.fact/project.yaml`) and `example/no-config` (which has none). Creating a project opens its setup
// (`onboarding.spec.ts`).

test("a new project is created onboarding and opens on its setup", async ({ page }) => {
  await page.goto("/projects");
  await page.getByRole("link", { name: "New project" }).click();
  await expect(page).toHaveURL(/\/new\/project$/);

  // a home with `.fact/` is used as it is: no Tasks
  await page.getByRole("radio", { name: "example/shop" }).check();
  await expect(page.getByText(/already has a .fact\/ folder/)).toBeVisible();
  await expect(page.getByRole("radiogroup", { name: "Tasks", exact: true })).toHaveCount(0);

  // a home without one asks where its tasks come from, nothing of how it merges or which agent it runs
  await page.getByRole("radio", { name: "example/no-config" }).check();
  await expect(page.getByRole("textbox", { name: "Project name" })).toHaveValue("no-config");
  const tasks = page.getByRole("radiogroup", { name: "Tasks", exact: true });
  await tasks.getByRole("radio", { name: /fact's own tasks/ }).check();
  await expect(page.getByRole("radiogroup", { name: "Agent" })).toHaveCount(0);
  await page.getByRole("button", { name: "Create project" }).click();

  await expect(page).toHaveURL(/\/projects\/no-config\/onboarding$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Set up no-config");
  // no tabs before the project is live
  await expect(page.getByRole("navigation", { name: "Project" })).toHaveCount(0);

  // every other page of the project opens its setup
  await page.goto("/projects/no-config/tasks");
  await expect(page).toHaveURL(/\/projects\/no-config\/onboarding$/);
});
