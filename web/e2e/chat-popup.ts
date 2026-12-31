import type { Page } from "@playwright/test";

/** The page of the chat a button just opened: over the page on a wide window, already it on a phone's. */
export async function openChatPage(page: Page) {
  if ((page.viewportSize()?.width ?? 0) < 1024) return;
  await page.getByRole("button", { name: "Open the chat's page" }).click();
}

/** Close the chat over the page, which covers what is under it. */
export async function closeChat(page: Page) {
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
}
