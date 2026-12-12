import { expect, test } from "./fixtures";

// The seeded API (`scripts/seeded_api.py`) has one run waiting at gate `needs_human-1`, a failed run, a PR
// to review and a task a run filed; its stand-in for Temporal answers the gate as the run's worker would, which resolves the notification.
test("an agent's question answered from the side pane leaves the unresolved list", async ({
  page,
}) => {
  await page.goto("/projects/demo/inbox");
  // a project's Inbox tab has its filters in the left sidebar, under Show
  const filters = page
    .getByRole("navigation", { name: "Inbox" })
    .getByRole("group", { name: "Show" });
  const all = filters.getByRole("button", { name: /^All \d+$/ });
  const count = async () => Number(/\d+/.exec((await all.textContent()) ?? "")?.[0]);
  await expect(all).toBeVisible();
  const before = await count();

  // one row per task: its notification type and what it needs under its title
  await page.getByRole("button", { name: /Needs instruction · implement asks/ }).click();
  const pane = page.getByRole("complementary", { name: "Inbox item" });
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("needs_human");
  await expect(pane.getByRole("region", { name: "Needs you" })).toContainText(
    "Needs instruction. The agent has a question.",
  );
  await pane.getByLabel("Your answer").fill("the name first");
  await pane.getByRole("button", { name: /Answer/ }).click();

  // the pane, always beside the list, opens the next item once the answer's refetches settle
  await expect(pane.getByRole("heading", { name: /waits for you at gate/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /implement asks/ })).toHaveCount(0);
  await expect.poll(count).toBeLessThan(before);
});

test("the pane is one card that scrolls inside itself, beside the list", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/projects/demo/inbox");
  await page.getByRole("button", { name: /Run failed · Checks failed/ }).click();

  const pane = page.getByRole("complementary", { name: "Inbox item" });
  // a failed run only informs: the pane shows what failed and links to the run
  await expect(pane.getByRole("region", { name: "What is asked" })).toContainText("Checks failed");
  // never cropped by the window. Polled: reading the failed run takes it out of the inbox and the pane opens the next
  // item, so for a moment there may be no pane to measure (`boundingBox` is null) or one not yet sized to the window.
  await expect
    .poll(async () => {
      const box = await pane.boundingBox();
      return box ? box.y + box.height : Number.POSITIVE_INFINITY;
    })
    .toBeLessThanOrEqual(720);
});

test("the gate's item shows its task in the pane", async ({ page }) => {
  await page.goto("/projects/demo/inbox");
  await page.getByRole("button", { name: /Needs instruction · implement asks/ }).click();

  const task = page
    .getByRole("complementary", { name: "Inbox item" })
    .getByRole("region", { name: "Task" });
  // the run waiting at the gate is of `gh:example/demo#2`, which the mirror holds
  await expect(task.getByRole("heading", { name: "Wire the settings form" })).toBeVisible();
  await expect(task.getByText(/^Loading\b/)).toHaveCount(0);
});
