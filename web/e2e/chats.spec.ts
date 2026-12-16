import { expect, test } from "./fixtures";

// Chats against the seeded API (`scripts/seeded_chats.py`): `demo` has a planning chat in each state, Answering, Your
// turn, Ready to commit and Draft, none opened yet, newest message first: Archive old runs (answering), Rename the
// queue states, Retry flaky checks once, Group runs by workflow (the draft).

const TITLES: [string, string, string, string] = [
  "Archive old runs",
  "Rename the queue states",
  "Retry flaky checks once",
  "Group runs by workflow",
];

test("a project's Chats tab lists its chats with their states; Your turn filters them", async ({
  page,
}) => {
  await page.goto("/projects/demo");
  const tab = page
    .getByRole("navigation", { name: "Project" })
    .getByRole("link", { name: /Chats/ });
  await expect(tab).toContainText("1");
  await tab.click();
  await expect(page).toHaveURL(/\/projects\/demo\/chats$/);

  const list = page.getByRole("list", { name: "Chats" });
  for (const [title, state] of [
    [TITLES[0], "Answering…"],
    [TITLES[1], "Your turn"],
    [TITLES[2], "Ready to commit"],
    [TITLES[3], "Draft"],
  ] as const) {
    await expect(list.getByRole("button", { name: new RegExp(title) })).toContainText(state);
  }
  await expect(list.getByRole("button")).toHaveText(TITLES.map((title) => new RegExp(title)));

  await page
    .getByRole("group", { name: "Show" })
    .getByRole("button", { name: "Your turn 1" })
    .click();
  await expect(list.getByRole("button")).toHaveText([new RegExp(TITLES[1])]);
});

test("a chat opens beside the list, its conversation and composer there", async ({ page }) => {
  await page.goto("/projects/demo/chats");
  await page.getByRole("button", { name: /Rename the queue states/ }).click();
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/fact%3Ademo%2Fplan-\d+$/);
  const chat = page.getByRole("region", { name: "Chat" });
  await expect(chat.getByText("Should Blocked become Waiting?")).toBeVisible();
  await expect(chat.getByRole("textbox", { name: "Message" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Chats" })).toBeVisible();
});

test("an open chat fills the window between its two sidebars, each resizable and remembered", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto("/projects/demo/chats");
  await page.getByRole("button", { name: /Rename the queue states/ }).click();

  const send = page.getByRole("button", { name: "Send", exact: true });
  await expect(send).toBeInViewport(); // the composer is docked, whatever the conversation's length
  const plan = await page.getByRole("region", { name: "Plan" }).boundingBox();
  const right = await page.evaluate(() => document.body.offsetWidth); // less the scrollbar's gutter
  expect((plan?.x ?? 0) + (plan?.width ?? 0)).toBe(right);
  expect((plan?.y ?? 0) + (plan?.height ?? 0)).toBe(900); // down to its bottom

  // the arrows move each splitter: right widens the left sidebar and narrows the right one
  const sidebars = [
    { name: "Resize the chat list", by: 32 },
    { name: "Resize the side panel", by: -32 },
  ];
  const widths: string[] = [];
  for (const { name, by } of sidebars) {
    const handle = page.getByRole("separator", { name });
    const width = String(Number(await handle.getAttribute("aria-valuenow")) + by);
    await handle.focus();
    await page.keyboard.press("ArrowRight");
    await expect(handle).toHaveAttribute("aria-valuenow", width);
    widths.push(width);
  }
  await page.reload();
  for (const [index, { name }] of sidebars.entries()) {
    await expect(page.getByRole("separator", { name })).toHaveAttribute(
      "aria-valuenow",
      widths[index] ?? "",
    );
  }
});

test("a long message grows the composer's field up to its limit, Send still in view", async ({
  page,
}) => {
  await page.goto("/projects/demo/chats/new");
  const field = page.getByRole("textbox", { name: "Message" });
  const empty = (await field.boundingBox())?.height ?? 0;
  await field.fill("a line\n".repeat(100));
  const grown = (await field.boundingBox())?.height ?? 0;
  expect(grown).toBeGreaterThan(empty * 2);
  expect(grown).toBeLessThanOrEqual(720 * 0.4 + 1);
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeInViewport();
});

test("Home's Chats lists every project's chats, and New chat asks which project", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Home" }).getByRole("link", { name: /Chats/ }).click();
  await expect(page).toHaveURL(/\/chats$/);
  const row = page
    .getByRole("list", { name: "Chats" })
    .getByRole("button", { name: /Archive old runs/ });
  await expect(row).toContainText("demo");

  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page.getByText("Which project?")).toBeVisible();
  await page.getByRole("menuitem", { name: "demo" }).click();
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/new$/);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeVisible();
});

test("the old planning URLs open the chat", async ({ page }) => {
  await page.goto("/projects/demo/tasks/gh%3Aexample%2Fdemo%231/plan");
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/gh%3Aexample%2Fdemo%231$/);
  await page.goto("/projects/demo/plan");
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/new$/);
});
