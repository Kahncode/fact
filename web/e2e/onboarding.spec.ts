import { expect, test } from "./fixtures";
import { PHONE } from "./phone";

// A new project's onboarding against the seeded API (`scripts/seeded_api.py`): `widgets` is onboarding with nothing
// run for it, `example/broken`'s `.fact/project.yaml` does not read, `example/shop`'s does, and `empty` is live. Its
// fake GitHub sends no webhook, so the page has Check again.

test("an onboarding project opens on its checklist, with the prompt for the person's agent", async ({
  page,
}) => {
  await page.goto("/projects");
  const row = page.getByRole("row", { name: /widgets/ });
  await expect(row).toContainText("Onboarding");
  await row.getByRole("link", { name: "widgets" }).click();
  await expect(page).toHaveURL(/\/projects\/widgets\/onboarding$/);

  await expect(page.getByRole("heading", { name: "Set up widgets" })).toBeVisible();
  const prompt = page.getByLabel("The prompt", { exact: true });
  await expect(prompt).toContainText("the project `widgets`");
  await expect(prompt).toContainText("runner pool `default`");
  await expect(prompt).toContainText("fact-check .fact");
  await expect(page.getByRole("button", { name: "Copy prompt" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Check again" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Abandon" })).toBeVisible();
});

test("a home whose config does not read says what is wrong, with a prompt to fix it", async ({
  page,
}) => {
  await page.goto("/new/project");
  await page.getByRole("radio", { name: "example/broken" }).check();
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/broken\/onboarding$/);

  await expect(page.getByRole("alert")).toContainText("does not read");
  await expect(page.getByLabel("The prompt", { exact: true })).toContainText("What fact says");
});

test("a home that already reads opens on Connect a runner", async ({ page }) => {
  await page.goto("/new/project");
  await page.getByRole("radio", { name: "example/shop" }).check();
  await page.getByRole("button", { name: "Create project" }).click();

  await expect(page).toHaveURL(/\/projects\/shop\/onboarding$/);
  await expect(page.getByRole("heading", { name: "shop is live" })).toBeVisible();
  await expect(page.getByRole("region", { name: /^Connect a runner to shop/ })).toBeVisible();
  await expect(page.getByLabel("The prompt", { exact: true })).toHaveCount(0);
});

test("a live project's setup ends on Connect a runner, and Connect later opens its Home", async ({
  page,
}) => {
  await page.goto("/projects/empty/onboarding");
  await expect(page.getByRole("heading", { name: "empty is live" })).toBeVisible();
  await expect(page.getByRole("region", { name: /^Connect a runner to empty/ })).toBeVisible();
  await page.getByRole("link", { name: /Connect later|Open empty/ }).click();
  await expect(page).toHaveURL(/\/projects\/empty$/);
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("an onboarding project's row opens its setup, from Home and from Projects", async ({
    page,
  }) => {
    for (const from of ["/", "/projects"]) {
      await page.goto(from);
      const list = page.getByRole("list", { name: "Projects", exact: true });
      await list.getByRole("link", { name: /^widgets/ }).tap();
      await expect(page).toHaveURL(/\/projects\/widgets\/onboarding$/);
    }
  });
});
