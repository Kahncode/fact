import { type Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { PHONE } from "./phone";

// A page the agent shows in a chat (docs/spec/chat-files.md), against the seeded API (`scripts/seeded_chats.py`): the
// last message of `demo`'s draft chat shows one, taller than its preview.

const OPEN = "Open The runs grouped by workflow";

async function openChat(page: Page) {
  await page.goto("/projects/demo/chats");
  await page.getByRole("button", { name: /Group runs by workflow/ }).click();
  const preview = page.getByRole("button", { name: OPEN });
  await preview.scrollIntoViewIfNeeded();
  await expect(
    page.frameLocator("[role=figure] iframe").getByText("Runs by workflow"),
  ).toBeVisible();
  return preview;
}

test("a page is used full screen, and reaches neither the app nor the network", async ({
  page,
}) => {
  const app = await page.goto("/projects/demo/chats");
  expect(app?.headers()["content-security-policy"]).toBe("frame-src 'self'");
  const preview = await openChat(page);
  await preview.click();
  const dialog = page.getByRole("dialog", { name: "The runs grouped by workflow" });
  const frame = dialog.frameLocator("iframe");
  await frame.getByRole("button", { name: "Show failed" }).click();
  await expect(frame.locator("#state")).toHaveText("Failed runs");

  const reached = await frame.locator("body").evaluate(async () => {
    const tried = async (reach: () => unknown) => {
      try {
        await reach();
        return "reached";
      } catch (error) {
        return (error as Error).name;
      }
    };
    return {
      app: await tried(() => window.parent.document.title),
      cookies: await tried(() => document.cookie),
      network: await tried(() => fetch("https://example.com", { mode: "no-cors" })),
      api: await tried(() => fetch("/api/v1/projects", { mode: "no-cors" })),
    };
  });
  expect(reached).toEqual({
    app: "SecurityError",
    cookies: "SecurityError",
    network: "TypeError",
    api: "TypeError",
  });

  await dialog.getByRole("button", { name: "Back to chat" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(preview).toBeFocused();

  const chat = page.url();
  await page.getByRole("button", { name: "Full screen: The runs grouped by workflow" }).click();
  await expect(dialog).toBeVisible();
  await page.goBack();
  await expect(dialog).toHaveCount(0);
  expect(page.url()).toBe(chat);
  await expect(preview).toBeVisible();
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("a drag that starts on a page's preview scrolls the conversation", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 420 }); // short, so the conversation scrolls
    const preview = await openChat(page);
    const pane = page.locator("[data-scroll=conversation]");
    const place = () => pane.evaluate((element) => element.scrollTop);
    const before = await place(); // scrolled down to the preview
    expect(before).toBeGreaterThan(50);
    const [box, view] = [await preview.boundingBox(), await pane.boundingBox()];
    if (!box || !view) throw new Error("the preview is not laid out");
    const top = Math.max(box.y, view.y);
    const bottom = Math.min(box.y + box.height, view.y + view.height);
    expect(bottom - top).toBeGreaterThan(20);

    const x = box.x + box.width / 2;
    const y = (top + bottom) / 2;
    const touch = await page.context().newCDPSession(page);
    const send = (
      type: "touchStart" | "touchMove" | "touchEnd",
      points: { x: number; y: number }[],
    ) => touch.send("Input.dispatchTouchEvent", { type, touchPoints: points });
    await send("touchStart", [{ x, y }]);
    for (let by = 20; by <= 100; by += 20) await send("touchMove", [{ x, y: y + by }]);
    await send("touchEnd", []);

    await expect.poll(place).toBeLessThan(before - 20);
    await expect(page.getByRole("dialog")).toHaveCount(0); // a drag opens nothing
  });
});
