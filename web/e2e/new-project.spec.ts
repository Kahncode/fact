import { expect, test } from "./fixtures";

// New project against the seeded API (`scripts/seeded_api.py`), whose fake GitHub App reaches `example/shop` (which has a
// `.fact/project.yaml`) and `example/no-config` (which has none). Creating a project starts its onboarding run in
// `_factory` (accepted, as no worker runs here, and recorded started at `detect`).

test("a new project is created onboarding and opens on its onboarding view", async ({ page }) => {
  await page.goto("/projects");
  await page.getByRole("link", { name: "New project" }).click();
  await expect(page).toHaveURL(/\/new\/project$/);

  // a home with `.fact/` is used as it is: no Tasks, but where its tasks run
  await page.getByRole("radio", { name: "example/shop" }).check();
  await expect(page.getByText(/already has a .fact\/ folder/)).toBeVisible();
  await expect(page.getByRole("radiogroup", { name: "Tasks", exact: true })).toHaveCount(0);
  await expect(page.getByRole("radiogroup", { name: "Where its tasks run" })).toBeVisible();

  // a home without one asks where its tasks come from, nothing of how it merges or which agent it runs
  await page.getByRole("radio", { name: "example/no-config" }).check();
  await expect(page.getByRole("textbox", { name: "Project name" })).toHaveValue("no-config");
  const tasks = page.getByRole("radiogroup", { name: "Tasks", exact: true });
  await tasks.getByRole("radio", { name: /fact's own tasks/ }).check();
  await expect(page.getByRole("radiogroup", { name: "Agent" })).toHaveCount(0);
  await page.getByRole("button", { name: "Create and onboard" }).click();

  await expect(page).toHaveURL(/\/projects\/no-config\/onboarding$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Onboarding no-config");
  // The stand-in records the start after the create's request committed the run, so on a slow machine it can land
  // between the page's first read and its stream's subscription, and the stream has no replay: wait for it, then reload.
  await expect
    .poll(async () => {
      const onboarding = (await (
        await page.request.get("/api/v1/projects/no-config/onboarding")
      ).json()) as {
        run?: { status?: string } | null;
      };
      return onboarding.run?.status;
    })
    .toBe("running");
  await page.reload();
  const stages = page.getByRole("navigation", { name: "Onboarding stages" });
  await expect(
    stages.getByRole("listitem", { name: /^Detect the repository: Current/ }),
  ).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Scaffold \.fact\/: To come/ })).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Configure/ })).toHaveCount(0);
  // no tabs before the project is active
  await expect(page.getByRole("navigation", { name: "Project" })).toHaveCount(0);

  // every other page of the project opens the onboarding view
  await page.goto("/projects/no-config/tasks");
  await expect(page).toHaveURL(/\/projects\/no-config\/onboarding$/);
});
