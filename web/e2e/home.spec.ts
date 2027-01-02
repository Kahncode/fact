import { expect, test } from "./fixtures";

// Home against the seeded API (`scripts/seeded_api.py`): `demo` is paused and has six runs, two failed. Running leaves
// out what waits for you, so it shows `fact:demo/seed-live` (`scripts/seeded_live.py`), whose agent step runs throughout,
// and not `gh:example/demo#2`, which waits at a gate.

test("a project's Home shows its banner, what needs you, its queue and its numbers", async ({
  page,
}) => {
  await page.goto("/projects/demo");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByRole("status").filter({ hasText: /^demo is paused/ })).toContainText(
    "fact starts nothing by itself.",
  );
  await expect(page.getByRole("heading", { name: /^Inbox/ })).toBeVisible();
  await expect(page.getByRole("group", { name: "Runs" })).toContainText("6");
  await expect(page.getByRole("img", { name: /^Runs per day: 6 runs over 7 days/ })).toBeVisible();
  // the seeded change set is still open: nothing merged
  await expect(
    page.getByRole("img", { name: /^Change sets merged per day: 0 change sets over 7 days/ }),
  ).toBeVisible();
  const running = page.getByRole("list", { name: "Running" });
  await expect(running).toContainText("demo/seed-live");
  await expect(running).not.toContainText("Wire the settings form");
  await expect(page.getByRole("heading", { name: /^Queue/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Next up/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Recently finished/ })).toBeVisible();
});

test("Home at / shows your projects, each a link to it, then what needs you", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText([
    "Your projects",
    /^Needs you \d+/,
  ]);
  const needs = page.getByRole("region", { name: /^Needs you/ });
  // what asks something of a person, by its task's priority, then the chat whose turn it is; the seed's news (a failed
  // run, a filed task) is no row
  await expect(needs.getByRole("listitem")).toContainText([
    "Wire the settings form",
    "Add the payments API key",
    "seed-passed",
    "Rename the queue states",
  ]);
  await expect(needs.getByRole("button")).toHaveCount(0);

  const projects = page.getByRole("region", { name: "Your projects" });
  const demo = projects.getByRole("link", { name: /^demo/ });
  await expect(demo).toContainText("Paused");
  await expect(projects.getByRole("link", { name: "Your projects" })).toHaveAttribute(
    "href",
    "/projects",
  );
  await demo.click();
  await expect(page).toHaveURL(/\/projects\/demo$/);
});

test("a row of Home's Needs you opens its item in Home's Inbox", async ({ page }) => {
  await page.goto("/");
  const needs = page.getByRole("list", { name: "Needs you" });
  await needs.getByRole("link", { name: /implement asks/ }).click();

  await expect(page).toHaveURL(/\/inbox\?item=\d+$/);
  const tabs = page.getByRole("navigation", { name: "Home" });
  await expect(tabs.getByRole("link")).toHaveText([/^Overview/, /^Inbox/, /^Chats/]);
  await expect(tabs.getByRole("link", { name: /^Inbox/ })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("complementary", { name: "Inbox item" })).toContainText(
    "The agent has a question.",
  );
});
