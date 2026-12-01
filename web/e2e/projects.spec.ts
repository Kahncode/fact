import { expect, test } from "@playwright/test";

// Projects and New project against the seeded API (`scripts/seeded_api.py`): `demo` has six runs, two failed; its
// fake GitHub App also reaches `example/shop` (a valid `.fact/project.yaml`) and `example/no-config` (none). The API
// registers the factory project, `factory`, itself.

test("the projects list shows each project's state and numbers of the last 7 days", async ({
  page,
}) => {
  await page.goto("/projects");

  const demo = page.getByRole("row", { name: /demo/ });
  await expect(demo).toContainText("Paused");
  // the seeded runs: two of the six failed, the change set is still open
  await expect(demo.getByRole("cell").nth(5)).toHaveText("2");
  await expect(page.getByRole("button", { name: /^Paused/ })).toContainText("1");
  await expect(page.getByRole("row", { name: /factory/ })).toContainText("Active");
});

test("a new project is checked, registered and opens on its Home", async ({ page }) => {
  await page.goto("/projects");
  await page.getByRole("link", { name: "New project" }).click();
  await expect(page).toHaveURL(/\/new\/project$/);

  await page.getByRole("radio", { name: "example/no-config" }).check();
  await expect(page.getByRole("alert")).toContainText(
    "example/no-config has no .fact/project.yaml",
  );

  // A seeded API still running from an earlier `pnpm e2e` (`reuseExistingServer`) has shop registered already.
  const shop = page.getByRole("radio", { name: "example/shop" });
  await expect(shop).toBeVisible();
  if (await shop.isDisabled()) {
    await expect(page.getByText("home of shop")).toBeVisible();
    await page.goto("/projects/shop");
  } else {
    await shop.check();
    await expect(page.getByRole("textbox", { name: "Project name" })).toHaveValue("shop");
    await page.getByRole("button", { name: "Register project" }).click();
  }

  await expect(page).toHaveURL(/\/projects\/shop$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  const tabs = page.getByRole("navigation", { name: "Project" });
  await expect(tabs.getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");
});
