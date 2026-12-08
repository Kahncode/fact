import { expect, test } from "./fixtures";

// Home against the seeded API (`scripts/seeded_api.py`): `demo` is paused and has six runs, two failed. Running leaves
// out what waits for you, so it shows `task:seed-live` (`scripts/seeded_live.py`), whose agent step runs throughout,
// and not `gh:example/demo#2`, which waits at a gate.

test("a project's Home shows its banner, what needs you, its queue and its numbers", async ({
  page,
}) => {
  await page.goto("/projects/demo");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  await expect(page.getByRole("status").filter({ hasText: /^Paused/ })).toContainText(
    "No new tasks start in demo",
  );
  await expect(page.getByRole("heading", { name: /^Inbox/ })).toBeVisible();
  await expect(page.getByRole("group", { name: "Runs" })).toContainText("6");
  await expect(page.getByRole("img", { name: /^Runs per day: 6 runs over 7 days/ })).toBeVisible();
  // the seeded change set is still open: nothing merged
  await expect(
    page.getByRole("img", { name: /^Change sets merged per day: 0 change sets over 7 days/ }),
  ).toBeVisible();
  const running = page.getByRole("list", { name: "Running" });
  await expect(running).toContainText("seed-live");
  await expect(running).not.toContainText("Wire the settings form");
  await expect(page.getByRole("heading", { name: /^Queue/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Next up/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Recently finished/ })).toBeVisible();
});

test("Home at / shows your projects, each a link to it, then your inbox across projects", async ({
  page,
}) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Home");
  const projects = page.getByRole("region", { name: "Your projects" });
  const demo = projects.getByRole("link", { name: /^demo/ });
  await expect(demo).toContainText("paused");
  await expect(projects.getByRole("link", { name: "All projects →" })).toHaveAttribute(
    "href",
    "/projects",
  );
  await expect(page.getByRole("heading", { name: "Inbox" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Inbox items" })).toBeVisible();

  await demo.click();
  await expect(page).toHaveURL(/\/projects\/demo$/);
});
