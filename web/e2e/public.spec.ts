import { expect, test } from "./fixtures";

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
    "Chats", // no count, though `demo` has a chat waiting on a person
    "Tasks",
    "Runs",
    "Insights",
    "Improve",
  ]);
  await expect(page.getByRole("link", { name: /^Notifications/ })).toHaveCount(0);
  await expect(page.getByRole("banner").getByRole("link", { name: /^Chats/ })).toHaveCount(1); // the tab alone
  await page.goto("/projects/demo/tasks");
  await expect(page.getByRole("button", { name: "New task" })).toBeDisabled();
  await page.goto("/projects/demo/runs");

  // a run going, waiting at its gate: its actions are there, and off, the gate's card's Stop with the run's own
  const row = page
    .getByRole("table", { name: "Runs" })
    .getByRole("row")
    .filter({ hasText: "gh:example/demo#2" });
  await row.getByRole("cell").last().click();
  await expect(page).toHaveURL(/\/projects\/demo\/runs\/[^/?]+/);
  const stops = page.getByRole("button", { name: "Stop", exact: true });
  await expect(stops).toHaveCount(2);
  for (const stop of await stops.all()) await expect(stop).toBeDisabled();
  await expect(page.getByRole("button", { name: "Add instruction" })).toBeDisabled();
  // a hover that lands while the page still lays out opens no tooltip: leave and hover again until it opens
  await expect(async () => {
    await page.mouse.move(0, 0);
    await stops.first().locator("..").hover();
    await expect(page.getByRole("tooltip").first()).toHaveText(READ_ONLY, { timeout: 1000 });
  }).toPass();

  await page.goto(`/projects/demo/tasks/${encodeURIComponent("gh:example/demo#1")}`);
  await expect(page.getByRole("button", { name: "Run now" })).toBeDisabled();

  // its Settings are not public: its Home opens
  await page.goto("/projects/demo/settings");
  await expect(page).toHaveURL(/\/projects\/demo$/);
});

test("signed out, a public project's Inbox opens read only: a review's card writes nothing", async ({
  page,
}) => {
  await page.goto("/projects/demo/inbox");
  // the inbox opens its first item once its list loads: wait for it, or it replaces the item clicked below. Its row
  // shows it opened, not the URL alone: signed out, a navigation waits on the root route's sign-in check, so the URL
  // holds the item before the inbox does, and the tasks loading meanwhile reorder the list and open its new first
  const items = page.getByRole("list", { name: "Items" });
  await expect(page).toHaveURL(/\/projects\/demo\/inbox\?item=\d+$/);
  await expect(items.locator("[aria-current=true]")).toHaveCount(1);
  await expect(
    page.getByRole("status").filter({ hasText: "Public view, read only." }),
  ).toBeVisible();
  // a review's card: the link to its PR is no answer, so it stays, and nothing in it writes (the answers a viewer sees
  // off, with their tooltip, are `roles.spec.ts`'s); the failed run's and the filed task's only inform
  const review = items.getByRole("button", { name: /Review · / });
  await review.click();
  await expect(review).toHaveAttribute("aria-current", "true");
  const pane = page.getByRole("complementary", { name: "Inbox item" });
  const card = pane.getByRole("region", { name: "Needs you" });
  await expect(card.getByRole("link", { name: /Review PR #7/ })).toBeVisible();
  await expect(card.getByRole("button", { disabled: false })).toHaveCount(0);
});

test("signed out, a public project's Chats and Improve open read only", async ({ page }) => {
  await page.goto("/projects/demo/chats");
  await expect(page.getByRole("button", { name: /New chat/ })).toBeDisabled();
  // a chat opens beside the list, its conversation there and its composer off
  await page.getByRole("list", { name: "Chats" }).getByRole("button").first().click();
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/[^/?]+/);
  await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();

  await page.goto("/projects/demo/improve");
  await expect(page).toHaveURL(/\/projects\/demo\/improve\/benchmarks$/);
  await expect(page.getByRole("button", { name: /Add task/ })).toBeDisabled();
  await page.goto("/projects/demo/improve/experiments/verify_tool");
  await expect(page.getByRole("button", { name: "Analyze" })).toBeDisabled();
  await page.goto("/projects/demo/improve/scorers");
  await expect(page.getByRole("button", { name: "Score past runs" }).first()).toBeDisabled();
  await page.getByRole("link", { name: "code_quality" }).click();
  await expect(page.getByRole("table", { name: "Scored runs" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Score past runs" })).toBeDisabled();
});

test("signed out, a private project goes to the login page", async ({ page }) => {
  await page.goto("/projects/widgets");
  await expect(page).toHaveURL(/\/login\?redirect=%2Fprojects%2Fwidgets$/);
});
