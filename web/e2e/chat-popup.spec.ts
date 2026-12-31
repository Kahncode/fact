import { expect, test } from "./fixtures";
import { PHONE } from "./phone";

// A chat over any page against the seeded API (docs/spec/ui-chats.md, A chat over any page): it starts about a task of
// `demo`, the planning agent (`scripts/seeded_planning.py`) asks what it asks every chat, and the chat stays while the
// person goes to another page.

const TASK = "/projects/demo/tasks/gh%3Aexample%2Fdemo%231";

test("a chat about the page follows the person to another, and its page shows it whole", async ({
  page,
}) => {
  await page.goto(TASK);
  await page
    .getByRole("banner")
    .getByRole("button", { name: /^Chats/ })
    .click();
  const popup = page.getByRole("dialog");
  await expect(popup.getByRole("textbox", { name: "Message" })).toBeFocused();
  await expect(popup.getByText(/^About #1/)).toBeVisible();

  await popup.getByRole("textbox", { name: "Message" }).fill("Export items as CSV");
  await popup.getByRole("button", { name: "Send" }).click();
  await expect(popup.getByText(/Should the export cover archived items/)).toBeVisible();
  await expect(popup.getByRole("link", { name: /^#1/ })).toBeVisible();

  await popup.getByRole("textbox", { name: "Message" }).fill("Not sure");
  await page
    .getByRole("navigation", { name: "Project" })
    .getByRole("link", { name: /Runs/ })
    .click();
  await expect(page).toHaveURL(/\/runs$/);
  await expect(popup.getByRole("textbox", { name: "Message" })).toHaveValue("Not sure");

  await popup.getByRole("button", { name: "Open the chat's page" }).click();
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/fact%3Ademo%2Fplan-\d+$/);
  await expect(popup).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Export items as CSV");
  await page.goBack();
  await expect(popup).toBeVisible();
});

test("moved by its title and resized, it is there again after a reload", async ({ page }) => {
  await page.goto(TASK);
  await page
    .getByRole("banner")
    .getByRole("button", { name: /^Chats/ })
    .click();
  const popup = page.getByRole("dialog");
  const box = async () => {
    const at = await popup.boundingBox();
    if (!at) throw new Error("the popup is not shown");
    return at;
  };
  const drag = async (from: { x: number; y: number }, dx: number, dy: number) => {
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(from.x + dx, from.y + dy, { steps: 3 });
    await page.mouse.up();
  };
  const title = popup.getByRole("button", { name: "New chat" }).first();
  await expect(title).toBeVisible();
  const opened = await box();

  await drag({ x: opened.x + 40, y: opened.y + 20 }, -300, -50);
  const moved = { ...opened, x: opened.x - 300, y: opened.y - 50 };
  await expect.poll(box).toEqual(moved);
  await expect(title).toHaveAttribute("aria-expanded", "false"); // a drag is no click

  await drag({ x: moved.x - 2, y: moved.y + moved.height + 2 }, -120, -60); // its bottom left corner
  const resized = {
    x: moved.x - 120,
    y: moved.y,
    width: moved.width + 120,
    height: moved.height - 60,
  };
  await expect.poll(box).toEqual(resized);

  await page.reload();
  await expect.poll(box).toEqual(resized);
  await title.click();
  await expect(title).toHaveAttribute("aria-expanded", "true");
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("the chats icon opens a chat full screen, and Back returns to the page", async ({
    page,
  }) => {
    await page.goto(TASK);
    const header = page.getByRole("banner");
    await header.getByRole("button", { name: /^Chats/ }).click();
    await expect(page.getByText(/^About #1/)).toBeVisible();
    await expect(header.getByRole("button", { name: "New chat" })).toBeVisible();
    await header.getByRole("button", { name: /^Back to/ }).click();
    await expect(page).toHaveURL(new RegExp(`${TASK}$`));
  });
});
