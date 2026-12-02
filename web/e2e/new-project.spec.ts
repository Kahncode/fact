import { expect, test } from "@playwright/test";

// New project against the seeded API (`scripts/seeded_api.py`), whose fake GitHub App reaches `example/shop`. Creating a
// project starts its onboarding run in `_factory` (accepted, as no worker runs here, and recorded started at `detect`),
// which the runs lists and Home would show, so this file runs after the others (`playwright.config.ts`).

test("a new project is created onboarding and opens on its onboarding view", async ({ page }) => {
  await page.goto("/projects");
  await page.getByRole("link", { name: "New project" }).click();
  await expect(page).toHaveURL(/\/new\/project$/);

  // A seeded API still running from an earlier `pnpm e2e` (`reuseExistingServer`) has shop registered already.
  const shop = page.getByRole("radio", { name: "example/shop" });
  await expect(shop).toBeVisible();
  if (await shop.isDisabled()) {
    await page.goto("/projects/shop");
  } else {
    await shop.check();
    await expect(page.getByRole("textbox", { name: "Project name" })).toHaveValue("shop");
    await page.getByRole("button", { name: "Create and onboard" }).click();
  }

  await expect(page).toHaveURL(/\/projects\/shop\/onboarding$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Onboarding shop");
  // The stand-in records the start after the create's request committed the run, so on a slow machine it can land
  // between the page's first read and its stream's subscription, and the stream has no replay: wait for it, then reload.
  await expect
    .poll(async () => {
      const onboarding = (await (
        await page.request.get("/api/v1/projects/shop/onboarding")
      ).json()) as {
        run?: { status?: string } | null;
      };
      return onboarding.run?.status;
    })
    .toBe("running");
  await page.reload();
  const stages = page.getByRole("navigation", { name: "Onboarding stages" });
  await expect(stages.getByRole("listitem", { name: /^Detect: Current/ })).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Configure: To come/ })).toBeVisible();
  // no tabs before the project is active
  await expect(page.getByRole("navigation", { name: "Project" })).toHaveCount(0);

  // every other page of the project opens the onboarding view
  await page.goto("/projects/shop/tasks");
  await expect(page).toHaveURL(/\/projects\/shop\/onboarding$/);
});
