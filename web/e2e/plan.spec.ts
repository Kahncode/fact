import { expect, test } from "@playwright/test";

// New task and the planning view against the seeded API (`scripts/seeded_api.py`): `demo` names `plan` as its planning
// workflow, and `seeded_planning` stands in for its interactive step: an opening reply with numbered questions, a
// proposal (a parent and one sub-issue) with the reply to the first message, and Apply saying what it created. It adds
// a session task and a run, so it runs after every other scenario (`playwright.config.ts`).

test("New task opens the planning view; a message brings a proposal, which Apply creates", async ({
  page,
}) => {
  await page.goto("/projects/demo/tasks");
  await page.getByRole("button", { name: "New task" }).click();
  await page.getByRole("textbox", { name: "First message" }).fill("Export items as CSV");
  await page.getByRole("button", { name: "Start planning" }).click();

  await expect(page).toHaveURL(/\/projects\/demo\/tasks\/fact%3Ademo%2Fplan-\d+\/plan$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Export items as CSV");
  const conversation = page.getByRole("region", { name: "Conversation" });
  await expect(conversation.getByText(/Should the export cover archived items/)).toBeVisible();
  await expect(page.getByText("No proposal yet")).toBeVisible();

  await page.getByRole("textbox", { name: "Message" }).fill("1.1 yes, 1.2 medium");
  await page.getByRole("button", { name: "Send" }).click();

  await expect(conversation.getByText("1.1 yes, 1.2 medium")).toBeVisible();
  const tasks = page.getByRole("list", { name: "Proposed tasks" });
  await expect(
    tasks.getByRole("listitem", { name: "feat(api): the CSV export route" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Create 2" }).click();

  await expect(page.getByRole("button", { name: "Update 2" })).toBeVisible();
  await expect(
    tasks
      .getByRole("listitem", { name: "feat(api): the CSV export route" })
      .getByRole("link", { name: "gh:example/demo#101", exact: true }),
  ).toBeVisible();
  await expect(conversation.getByText(/Created gh:example\/demo#100/)).toBeVisible();
});
