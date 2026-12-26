import { expect, test } from "./fixtures";
import { chatSwitch, expectFillsWindow, PHONE, sheet } from "./phone";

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
  // it opens on the newest chat waiting on the person
  await expect(page).toHaveURL(/\/projects\/demo\/chats\/fact%3Ademo%2Fplan-\d+$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(TITLES[1]);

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
  const conversation = chat.getByRole("region", { name: "Conversation" });
  await expect(conversation.getByText(/read the same in the queue/)).toBeVisible();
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

test("the composer's field is dragged up from its top right corner, Send still in view", async ({
  page,
}) => {
  await page.goto("/projects/demo/chats/new");
  const field = page.getByRole("textbox", { name: "Message" });
  await expect(field).toBeEnabled();
  const handle = page.getByRole("separator", { name: "Resize the message" });
  await expect(page.getByRole("list", { name: "Chats" })).toBeVisible(); // the page is laid out
  const height = async () => (await field.boundingBox())?.height ?? 0;
  const empty = await height();

  const drag = async (by: number) => {
    const { width } = (await handle.boundingBox()) ?? { width: 0 };
    await handle.hover({ position: { x: width - 8, y: 5 } }); // once it is still, in its corner
    const box = await handle.boundingBox();
    const [x, y] = [(box?.x ?? 0) + width - 8, (box?.y ?? 0) + 5];
    await page.mouse.down();
    await page.mouse.move(x, y + by, { steps: 3 });
    await page.mouse.up();
  };
  await drag(-100);
  await expect.poll(height).toBe(empty + 100);
  await drag(-600);
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeInViewport({
    ratio: 1,
  });
  await handle.dblclick({ position: { x: 100, y: 3 } });
  await expect.poll(height).toBe(empty); // its text's own again
});

test("Home's Chats lists every project's chats, and New chat asks which project", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Home" }).getByRole("link", { name: /Chats/ }).click();
  await expect(page).toHaveURL(/\/chats\?project=demo&key=/); // the newest waiting on the person, opened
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

test.describe("on a phone", () => {
  test.use(PHONE);

  for (const { scope, path, list, bar } of [
    { scope: "a project's", path: "/projects/demo/chats", list: /\/demo\/chats$/, bar: "Project" },
    { scope: "Home's", path: "/chats", list: /\/chats$/, bar: "Home" },
  ]) {
    test(`${scope} Chats is the list alone; a chat opens in its place, filling the window`, async ({
      page,
    }) => {
      await page.goto(path);
      const rows = page.getByRole("list", { name: "Chats" });
      const bottomBar = page.getByRole("navigation", { name: bar });
      await expect(rows.getByRole("button")).toHaveText(TITLES.map((title) => new RegExp(title)));
      await expect(page.getByRole("region", { name: "Chat", exact: true })).toHaveCount(0);
      await expect(page).toHaveURL(list);
      await expect(bottomBar).toBeVisible();

      await rows.getByRole("button", { name: new RegExp(TITLES[1]) }).click();
      const header = page.getByRole("banner");
      await expect(header.getByRole("heading", { level: 1 })).toHaveText(TITLES[1]);
      await expect(header.getByRole("status")).toHaveText("Waiting for you");
      await expect(header).toContainText(/demo · .* · \$/);
      await expect(rows).toHaveCount(0);
      await expect(bottomBar).toHaveCount(0);
      await expect(chatSwitch(page, "Chat")).toBeInViewport({ ratio: 1 });
      await expect(page.getByText("Should Blocked become Waiting?")).toBeInViewport();
      const send = page.getByRole("button", { name: "Send", exact: true });
      await expect(send).toBeInViewport({ ratio: 1 });
      const field = page.getByRole("textbox", { name: "Message" });
      expect(
        await field.evaluate((element) => parseFloat(getComputedStyle(element).fontSize)),
      ).toBeGreaterThanOrEqual(16); // iOS zooms into a smaller one
      await expectFillsWindow(page);

      await header.getByRole("button", { name: "Back to Chats" }).click();
      await expect(page).toHaveURL(list);
      await expect(rows).toBeVisible();
      await expect(bottomBar).toBeVisible();
    });
  }

  test("the composer stays above the phone's keyboard", async ({ page }) => {
    // the keyboard shrinks the visual viewport alone, as on iOS
    await page.addInitScript(() => {
      const visual = new EventTarget();
      Object.assign(visual, { scale: 1, offsetTop: 0, height: window.innerHeight });
      Object.defineProperty(window, "visualViewport", { value: visual });
    });
    // the project's problem banner, held until the keyboard is open, then moves the chat down
    let release: () => void = () => undefined;
    const opened = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route(/\/projects\/demo\/problems$/, async (route) => {
      await opened;
      await route.continue();
    });
    await page.goto("/projects/demo/chats/new");
    const send = page.getByRole("button", { name: "Send", exact: true });
    const bottom = async () => {
      const box = await send.boundingBox();
      return (box?.y ?? 0) + (box?.height ?? 0);
    };
    await expect.poll(bottom).toBeGreaterThan(500);
    await page.evaluate(() => {
      Object.assign(window.visualViewport ?? {}, { height: 500 });
      window.visualViewport?.dispatchEvent(new Event("resize"));
    });
    await expect.poll(bottom).toBeLessThanOrEqual(500);
    await expect(page.getByRole("banner")).toBeInViewport({ ratio: 1 });

    const problem = page.getByText("demo is paused");
    await expect(problem).toHaveCount(0);
    release();
    await expect(problem).toBeVisible();
    await expect.poll(bottom).toBeLessThanOrEqual(500);
  });

  test("the plan and back keeps the typed message and the conversation's place", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 420 }); // short, so the conversation scrolls
    await page.goto("/projects/demo/chats");
    await page.getByRole("button", { name: new RegExp(TITLES[2]) }).click();
    const field = page.getByRole("textbox", { name: "Message" });
    await field.fill("One more thing");
    const pane = page.locator("[data-scroll=conversation]");
    const place = () => pane.evaluate((element) => element.scrollTop);
    // the messages load after the composer shows, and the pane scrolls no further than what it holds
    await expect(pane.getByText("The plan is complete: one task, ready to commit.")).toBeVisible();
    await pane.evaluate((element) => {
      element.scrollTop = 40;
    });
    expect(await place()).toBe(40);

    await chatSwitch(page, /^Plan \d+$/).click();
    await expect(page.getByRole("region", { name: "Plan" })).toBeVisible();
    await expect(field).toBeHidden();
    await expectFillsWindow(page);

    await chatSwitch(page, "Chat").click();
    await expect(field).toHaveValue("One more thing");
    expect(await place()).toBe(40);
  });

  test("the `⋯` sheet holds Pause, the model and Discard; an action that is off says why", async ({
    page,
  }) => {
    await page.goto("/projects/demo/chats/new");
    const field = page.getByRole("textbox", { name: "Message" });
    await field.fill("Not sent yet");
    const more = page.getByRole("button", { name: "More actions" });
    await more.click();
    const actions = sheet(page, "More actions");
    await expect(actions.getByRole("button", { name: "Pause" })).toBeDisabled();
    await expect(actions.getByRole("button", { name: "Discard" })).toBeDisabled();
    await expect(actions.getByText("Nothing exists before your first message")).toHaveCount(2);
    await page.keyboard.press("Escape");

    // the commit stays in view, off: a tap says why
    const commit = page.getByRole("button", { name: "Commit plan" });
    await expect(commit).toBeInViewport({ ratio: 1 });
    await commit.locator("..").tap();
    const why = page.locator("[data-side]").filter({ hasText: "has not finished its plan" });
    await expect(why).toBeInViewport({ ratio: 1 });
    await expect(field).toHaveValue("Not sent yet"); // nothing was sent
  });
});
