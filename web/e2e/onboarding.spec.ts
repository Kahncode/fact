import { expect, test } from "./fixtures";

// A new project's setup against the seeded API (`scripts/seeded_api.py`): `widgets` is onboarding with its PR open, and
// the stand-in for the `onboard` workflow (`scripts/seeded_edit.py`) answers the session of a project created here.

test("an onboarding project opens on its setup, waiting for its PR to be merged", async ({
  page,
}) => {
  await page.goto("/projects");
  const row = page.getByRole("row", { name: /widgets/ });
  await expect(row).toContainText("Onboarding");
  await row.getByRole("link", { name: "widgets" }).click();
  await expect(page).toHaveURL(/\/projects\/widgets\/onboarding$/);

  await expect(page.getByRole("heading", { name: "Set up widgets" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "pnpm test", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /Review on GitHub/ })).toHaveAttribute(
    "href",
    "https://github.com/example/widgets/pull/3",
  );
  await expect(page.getByText("Waiting for the PR to be merged")).toBeVisible();
  await expect(page.locator("main")).not.toContainText(/_factory|paid by|Open the step/);
});

test("a new project is set up in a chat, which changes the config and opens the PR", async ({
  page,
}) => {
  await page.goto("/new/project");
  await page.getByRole("radio", { name: "example/no-config" }).check();
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/no-config\/onboarding$/);

  await expect(page.getByRole("cell", { name: "pnpm test", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Open PR" })).toBeEnabled();
  await page.getByRole("textbox", { name: "Message" }).fill("Run the e2e tests too");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Run the e2e tests too")).toBeVisible();

  await page.getByRole("button", { name: "Open PR" }).click();
  await expect(page.getByText("Waiting for the PR to be merged")).toBeVisible();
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
