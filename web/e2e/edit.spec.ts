import { type Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { closeChat, openChatPage } from "./chat-popup";
import { chatSwitch, PHONE } from "./phone";

// Settings' AI edit against the seeded API (`scripts/seeded_api.py`): the click starts an ordinary chat with its default
// message, whose agent `seeded_planning` stands in for: it answers, and a message gets a `.fact/project.yaml` change, a
// passing `fact-check` and a PR to open; Open PR records a made-up PR and ends the run.

/** A chat's address, beside the Chats list. */
const CHAT_URL = /\/projects\/demo\/chats\/fact(:|%3A)demo(\/|%2F)plan-\d+$/;

/** Settings' AI edit: a new chat opens on the message sent and the agent's reply; then its page. */
async function startEdit(page: Page) {
  await page.goto("/projects/demo/settings");
  await page.getByRole("button", { name: "AI edit" }).click();
  await openChatPage(page);
  await expect(page).toHaveURL(CHAT_URL);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "What is out of date in `.fact/`?",
  );
  await expect(
    page.getByRole("region", { name: "Conversation" }).getByText(/What would you like to change/),
  ).toBeVisible();
}

test("AI edit starts a chat whose .fact/ change Open PR opens a PR for, and a second click starts another", async ({
  page,
}) => {
  await startEdit(page);
  const first = page.url();
  await page.getByRole("textbox", { name: "Message" }).fill("Raise the fact range");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(
    page.getByRole("region", { name: "Changes" }).getByText('+fact: ">=0.9"'),
  ).toBeVisible();
  await page.getByRole("button", { name: "Open PR" }).click();

  await expect(page.getByRole("status").getByText("In review")).toBeVisible();
  await expect(page.getByRole("link", { name: "Review PR" })).toHaveAttribute(
    "href",
    "https://github.com/example/demo/pull/50",
  );

  await page.goto("/projects/demo/settings");
  await closeChat(page); // the first one's, back on a page outside Chats
  await startEdit(page);
  expect(page.url()).not.toBe(first);
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("the chat's switch reads Chat | Changes, its diff behind it", async ({ page }) => {
    await startEdit(page);
    await page.getByRole("textbox", { name: "Message" }).fill("Raise the fact range");
    await page.getByRole("button", { name: "Send" }).click();
    await chatSwitch(page, "Changes 1").click();
    await page.getByRole("region", { name: "Changes" }).getByText(".fact/project.yaml").click();
    await expect(page.getByText('+fact: ">=0.9"')).toBeVisible();
    await chatSwitch(page, "Chat").click();
    await expect(page.getByRole("button", { name: "Open PR" })).toBeInViewport({ ratio: 1 });
  });
});
