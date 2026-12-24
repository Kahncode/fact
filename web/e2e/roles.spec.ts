import { type Page } from "@playwright/test";

import { expect, roleCookie, test, type Role, type SeededApi } from "./fixtures";

// Each role on the private project `vault` against the seeded API (`scripts/seeded_roles.py`): a viewer reads it, its
// Inbox included, with every call to action off and the viewer's banner; a member acts but has no Settings; an admin
// has Settings and its Danger zone. What each sees comes from the project's `access` alone (`web/src/lib/access.ts`).

test.use({ storageState: { cookies: [], origins: [] } });

const VIEWER_HINT =
  "You can view this project, not change it: that needs write access to its repository on GitHub.";

async function signInAs(page: Page, role: Role, api: SeededApi) {
  await page.context().addCookies([roleCookie(api, role)]);
}

function tabs(page: Page) {
  return page.getByRole("navigation", { name: "Project" }).getByRole("link");
}

test("a viewer reads vault: the viewer's banner, no Settings, New task off", async ({
  page,
  seededApi,
}) => {
  await signInAs(page, "viewer", seededApi);
  await page.goto("/projects/vault");
  await expect(page).toHaveURL(/\/projects\/vault$/);
  await expect(page.getByRole("status").filter({ hasText: "Read only." })).toContainText(
    "Your access comes from GitHub: write access to its repository lets you act here.",
  );
  await expect(page.getByRole("link", { name: "Sign in" })).toHaveCount(0);
  await expect(tabs(page)).toHaveText([
    "Home",
    "Inbox1", // its held task
    "Chats",
    "Tasks",
    "Runs",
    "Insights",
    "Improve",
  ]);
  await page.goto("/projects/vault/tasks");
  const newTask = page.getByRole("button", { name: "New task" });
  await expect(newTask).toBeDisabled();
  // the header and the list settle first: a link or the list arriving after the hover moves the button from under the
  // pointer, and the tooltip never opens
  await expect(page.getByRole("link", { name: "Open task tracker" })).toBeVisible();
  await expect(page.getByText("No open tasks")).toBeVisible();
  // A hover that lands while the Tasks page still lays out opens no tooltip (the pointer never moves over the
  // trigger again): leave and hover again until it opens.
  await expect(async () => {
    await page.mouse.move(0, 0);
    await newTask.locator("..").hover();
    await expect(page.getByRole("tooltip").first()).toHaveText(VIEWER_HINT, { timeout: 1000 });
  }).toPass();

  await page.goto("/projects/vault/settings");
  await expect(page).toHaveURL(/\/projects\/vault$/);
});

test("a viewer opens vault's Inbox: its held task, Done and Chat off", async ({
  page,
  seededApi,
}) => {
  await signInAs(page, "viewer", seededApi);
  await page.goto("/projects/vault/inbox");
  await expect(page).toHaveURL(/\/projects\/vault\/inbox/);
  // the one item opens by itself
  const pane = page.getByRole("complementary", { name: "Inbox item" });
  await expect(pane.getByRole("heading", { name: "Rotate the vault keys" }).first()).toBeVisible();
  const done = pane.getByRole("button", { name: "Done" });
  await expect(done).toBeDisabled();
  await expect(pane.getByRole("button", { name: "Chat", exact: true })).toBeDisabled();
  await expect(async () => {
    await page.mouse.move(0, 0);
    await done.locator("..").hover();
    await expect(page.getByRole("tooltip").first()).toHaveText(VIEWER_HINT, { timeout: 1000 });
  }).toPass();
});

test("a member acts on vault: the Inbox, New task on, no Settings", async ({ page, seededApi }) => {
  await signInAs(page, "member", seededApi);
  await page.goto("/projects/vault");
  await expect(tabs(page)).toHaveText([
    "Home",
    "Inbox1", // its held task
    "Chats",
    "Tasks",
    "Runs",
    "Insights",
    "Improve",
  ]);
  await page.goto("/projects/vault/tasks");
  await expect(page.getByRole("button", { name: "New task" })).toBeEnabled();
  await expect(page.getByRole("status").filter({ hasText: "Read only." })).toHaveCount(0);

  await page.goto("/projects/vault/settings");
  await expect(page).toHaveURL(/\/projects\/vault$/);
});

test("an admin of vault has Settings and its Danger zone", async ({ page, seededApi }) => {
  await signInAs(page, "admin", seededApi);
  await page.goto("/projects/vault");
  await expect(tabs(page)).toHaveText([
    "Home",
    "Inbox1", // its held task
    "Chats",
    "Tasks",
    "Runs",
    "Insights",
    "Improve",
    "Settings",
  ]);
  await tabs(page).filter({ hasText: "Settings" }).click();
  await expect(page).toHaveURL(/\/projects\/vault\/settings$/);
  await expect(page.getByText("Danger zone")).toBeVisible();
  await expect(page.getByRole("button", { name: "Pause project" })).toBeEnabled();
});
