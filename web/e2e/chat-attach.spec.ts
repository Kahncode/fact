import { expect, test } from "./fixtures";
import { expectFillsWindow, PHONE } from "./phone";

// A person attaches a picture on a phone (docs/spec/chat-files.md, What a person attaches), against the seeded API.

test.use(PHONE);

const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
);

test("a picture attached and sent alone opens full screen in the conversation", async ({
  page,
}) => {
  await page.goto("/projects/demo/chats/new");
  await page.getByRole("textbox", { name: "Message" }).fill("Show the runs as a list");
  await page.getByRole("button", { name: "Send" }).click();
  const chat = page.getByRole("region", { name: "Conversation" });
  await expect(page.getByRole("group", { name: "The agent asks" })).toBeVisible();

  const attach = page.getByRole("button", { name: "Attach files" });
  const box = await attach.boundingBox();
  expect(box?.height).toBeGreaterThanOrEqual(44);
  const choosing = page.waitForEvent("filechooser");
  await attach.click();
  await (await choosing).setFiles({ name: "list.png", mimeType: "image/png", buffer: PIXEL });
  await expect(page.getByRole("button", { name: "Remove list.png" })).toBeVisible();
  await expectFillsWindow(page);
  await page.getByRole("button", { name: "Skip" }).click();
  await page.getByRole("button", { name: "Send" }).click(); // the file alone answers the last one

  const open = chat.getByRole("button", { name: "Open list.png" });
  await open.click();
  const picture = page.getByRole("dialog", { name: "list.png" }).getByRole("img");
  await expect(picture).toBeVisible();
  await expect
    .poll(() => picture.evaluate((image: HTMLImageElement) => image.naturalWidth))
    .toBe(1);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});
