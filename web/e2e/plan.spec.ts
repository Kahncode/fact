import { type Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { chatSwitch, PHONE, sheet } from "./phone";

// The planning page against the seeded API (`scripts/seeded_api.py`): `demo` names `plan` as its planning workflow, and
// `seeded_planning` stands in for its interactive step: an opening reply that asks two questions, then a reply carrying a
// proposal (a parent and one sub-issue) that says the plan is complete, with a spec file changed; Commit plan says what
// it created, Pause ends the run keeping its draft, the answers to a draft's questions start it again and Discard
// deletes the draft, leaving the composer, whose Send continues the session.
// The session is a chat: it opens in the Chats tab beside the list.

/** New task's empty chat; the first Send creates the session task and opens its chat. */
async function startSession(page: Page, message: string) {
  await page.goto("/projects/demo/tasks");
  await page.getByRole("button", { name: "New task" }).click();
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/new$/);
  await expect(page.getByRole("button", { name: /Commit plan/ })).toBeDisabled();
  await page.getByRole("textbox", { name: "Message" }).fill(message);
  await page.getByRole("button", { name: "Send" }).click();

  await expect(page).toHaveURL(/\/projects\/demo\/chats\/fact%3Ademo%2Fplan-\d+$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(message);
  await expect(
    page
      .getByRole("group", { name: "The agent asks" })
      .getByText("Should the export cover archived items too?"),
  ).toBeVisible();
}

test("a message gets a proposal, and Commit plan lands it and files its tasks", async ({
  page,
}) => {
  await startSession(page, "Export items as CSV");
  await expect(page.getByText("No proposal yet")).toBeVisible();

  const card = page.getByRole("group", { name: "The agent asks" });
  await card.getByRole("button", { name: /^No/ }).click();
  await page.getByRole("textbox", { name: "Message" }).fill("Whenever it fits");
  await page.getByRole("button", { name: "Send" }).click();

  const conversation = page.getByRole("region", { name: "Conversation" });
  await expect(conversation.getByRole("definition")).toHaveText(["No", "Whenever it fits"]);
  await expect(card).toHaveCount(0);
  const route = page
    .getByRole("list", { name: "Proposed tasks" })
    .getByRole("listitem", { name: "feat(api): the CSV export route" });
  await expect(route).toBeVisible();
  await page.getByRole("button", { name: "Spec 1" }).click();
  await expect(page.getByText("+Items export as CSV, archived ones left out.")).toBeVisible();

  await expect(
    page.getByRole("heading", { level: 2, name: /^docs\(spec\): items export as CSV/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: /Commit plan/ }).click();

  await expect(page.getByRole("status").getByText("Committed")).toBeVisible();
  await page.getByRole("button", { name: "Tasks 2" }).click();
  await expect(route.getByRole("link", { name: "gh:example/demo#101", exact: true })).toBeVisible();
  await expect(conversation.getByText(/Created gh:example\/demo#100/)).toBeVisible();
  await expect(
    page
      .getByRole("form", { name: "Message the planner" })
      .getByRole("button", { name: "New chat" }),
  ).toBeVisible();
});

test("Pause keeps the draft, answering its questions resumes it; Discard asks first and deletes it", async ({
  page,
}) => {
  await startSession(page, "Import items from CSV");

  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByRole("status").getByText("Draft saved")).toBeVisible();
  // The draft asks its two questions still: Send answers the one shown, and the last answer resumes the session.
  const card = page.getByRole("group", { name: "The agent asks" });
  await page.getByRole("textbox", { name: "Message" }).fill("Skip empty rows");
  await page.getByRole("button", { name: "Send" }).click();
  await card.getByRole("button", { name: /^Medium/ }).click();
  await expect(page.getByRole("status").getByText("Waiting for you")).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Conversation" }).getByText("Skip empty rows"),
  ).toBeVisible();

  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Discard this draft?" })
    .getByRole("button", { name: "Discard draft" })
    .click();
  await expect(page.getByRole("status").getByText("Discarded")).toBeVisible();
  // Nothing starts without a message: the discarded session keeps its composer, and Send continues it.
  await expect(page.getByRole("textbox", { name: "Message" })).toBeEditable();
  await expect(page.getByRole("button", { name: "Discard draft" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Plan", exact: true })).toHaveCount(0);
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("a plan is read and asked about beside its chat, and the draft discarded from the sheet", async ({
    page,
  }) => {
    await page.goto("/projects/demo/chats/new");
    const field = page.getByRole("textbox", { name: "Message" });
    await field.fill("Export items as CSV");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText(/Should the export cover archived items/)).toBeVisible();
    await page.getByRole("button", { name: "Take every recommendation" }).click();

    await expect(page.getByRole("button", { name: /Commit plan/ })).toBeEnabled();
    await expect(page.getByRole("button", { name: /Commit plan/ })).toBeInViewport({ ratio: 1 });
    await chatSwitch(page, "Plan 3").click(); // two tasks and a spec file, one under the other
    const plan = page.getByRole("region", { name: "Plan" });
    await expect(plan.getByRole("heading", { name: "Tasks 2" })).toBeVisible();
    await expect(plan.getByRole("heading", { name: "Spec 1" })).toBeVisible();
    const route = plan.getByRole("listitem", { name: "feat(api): the CSV export route" });
    await route.getByRole("button", { name: "Details" }).click();
    await route.getByRole("button", { name: "Ask the planner about this" }).click();
    await expect(field).toBeFocused();
    await expect(field).toHaveValue(/the CSV export route/);

    await page.getByRole("button", { name: "More actions" }).click();
    await sheet(page, "More actions").getByRole("button", { name: "Discard" }).click();
    await page
      .getByRole("dialog", { name: "Discard this draft?" })
      .getByRole("button", { name: "Discard draft" })
      .click();
    await expect(page.getByRole("status").getByText("Discarded")).toBeVisible();
  });
});
