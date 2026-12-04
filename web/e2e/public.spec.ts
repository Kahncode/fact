import { expect, test } from "@playwright/test";

// The public view against the seeded API (`scripts/seeded_api.py`): `demo` is public, so a visitor who is not signed
// in reads it, read only, with every call to action shown but off, its Inbox included; `widgets` (onboarding) is
// private, so it is the login page.

test.use({ storageState: { cookies: [], origins: [] } });

const READ_ONLY = "This is a public view: it cannot be modified.";

test("signed out, a public project opens read only", async ({ page }) => {
  await page.goto("/projects/demo/runs");
  await expect(page).toHaveURL(/\/projects\/demo\/runs$/);
  await expect(
    page.getByRole("status").filter({ hasText: "Public view, read only." }),
  ).toContainText("Sign in to interact.");
  await expect(page.getByRole("navigation", { name: "Project" }).getByRole("link")).toHaveText([
    "Home",
    "Inbox",
    "Tasks",
    "Runs",
    "Insights",
  ]);
  await expect(page.getByRole("link", { name: /^Notifications/ })).toHaveCount(0);
  await page.goto("/projects/demo/tasks");
  await expect(page.getByRole("button", { name: "New task" })).toBeDisabled();
  await page.goto("/projects/demo/runs");

  // a run going: its actions are there, and off (its gate may be answered by now: `inbox.spec.ts` approves it)
  const row = page
    .getByRole("table", { name: "Runs" })
    .getByRole("row")
    .filter({ hasText: "task:seed-running" });
  await row.getByRole("cell").last().click();
  await expect(page).toHaveURL(/\/projects\/demo\/runs\/[^/?]+/);
  const stop = page.getByRole("button", { name: "Stop", exact: true });
  await expect(stop).toBeDisabled();
  await expect(page.getByRole("button", { name: "Add instruction" })).toBeDisabled();
  await stop.locator("..").hover();
  await expect(page.getByRole("tooltip").first()).toHaveText(READ_ONLY);

  await page.goto(`/projects/demo/tasks/${encodeURIComponent("gh:example/demo#1")}`);
  await expect(page.getByRole("button", { name: "Run now" })).toBeDisabled();

  // its Settings are not public: its Home opens
  await page.goto("/projects/demo/settings");
  await expect(page).toHaveURL(/\/projects\/demo$/);
});

test("signed out, a public project's Inbox opens read only: its items, every answer off", async ({
  page,
}) => {
  await page.goto("/projects/demo/inbox");
  await expect(page).toHaveURL(/\/projects\/demo\/inbox/);
  await expect(
    page.getByRole("status").filter({ hasText: "Public view, read only." }),
  ).toBeVisible();
  // the task a run filed, which no scenario triages (the gate may be answered by now: `inbox.spec.ts` approves it)
  await page.getByRole("button", { name: /Filed · a run filed it/ }).click();
  const pane = page.getByRole("complementary", { name: "Inbox item" });
  await expect(pane.getByRole("heading", { name: "Pick a form library" }).first()).toBeVisible();
  const plan = pane.getByRole("button", { name: "Plan" });
  await expect(plan).toBeDisabled();
  // every answer of its card is off (Mark ready too, once the task's state is read)
  await expect(
    pane.getByRole("region", { name: "Needs you" }).getByRole("button", { disabled: false }),
  ).toHaveCount(0);
  await expect(async () => {
    await page.mouse.move(0, 0);
    await plan.locator("..").hover();
    await expect(page.getByRole("tooltip").first()).toHaveText(READ_ONLY, { timeout: 1000 });
  }).toPass();

  // a review's: the link to its PR is no answer, so it stays; the failed run's only informs
  await page.getByRole("button", { name: /Review · / }).click();
  await expect(pane.getByRole("link", { name: /Review PR #7/ })).toBeVisible();
});

test("signed out, a private project goes to the login page", async ({ page }) => {
  await page.goto("/projects/widgets");
  await expect(page).toHaveURL(/\/login\?redirect=%2Fprojects%2Fwidgets$/);
});
