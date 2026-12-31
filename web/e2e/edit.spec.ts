import { type Page, type PlaywrightWorkerArgs } from "@playwright/test";

import { expect, test, type SeededApi } from "./fixtures";
import { chatSwitch, PHONE } from "./phone";

// AI edit's chat against the seeded API (`scripts/seeded_api.py`): Settings' AI edit starts `demo`'s edit, the built-in
// `edit` workflow, for which `seeded_edit` stands in: the click sends its default message, the agent answers it, `fact-check` has not run before a
// message, a message gets a reply, a `.fact/project.yaml` change and a passing `fact-check`; Open PR records a made-up
// PR and ends the run, Pause ends it keeping its draft.

/** The edit's own chat, beside the Chats list. */
const EDIT_URL = /\/projects\/demo\/chats\/fact(:|%3A)demo(\/|%2F)edit-\d+$/;

/** Settings' AI edit: the edit starts and its chat opens on the message sent and the agent's reply. */
async function startEdit(page: Page) {
  await page.goto("/projects/demo/settings");
  await page.getByRole("button", { name: "AI edit" }).click();
  await expect(page).toHaveURL(EDIT_URL);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Edit .fact/ of demo");
  await expect(
    page
      .getByRole("region", { name: "Conversation" })
      .getByText("What is out of date in `.fact/`?"),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Conversation" }).getByText(/What would you like to change/),
  ).toBeVisible();
}

/** `demo`'s newest `.fact/` refused with `error`, as a worker reports it: its banner offers Fix with AI. */
async function refuseConfig(
  playwright: PlaywrightWorkerArgs["playwright"],
  api: SeededApi,
  error: string,
) {
  const request = await playwright.request.newContext({ extraHTTPHeaders: api.service });
  const refused = await request.post(`${api.url}/api/v1/notifications`, {
    data: {
      notification_type: "error",
      project: "demo",
      title: "fact refused the newest .fact/ of demo",
      body: error,
      dedupe_key: "version_refused:demo:seeded:",
      refusal: { class: "project", file: ".fact/workflows/standard.py" },
    },
  });
  expect(refused.ok(), await refused.text()).toBe(true);
  await request.dispose();
}

test("the click starts the edit, Open PR waits for fact-check, then opens the PR, which Settings shows and AI edit opens", async ({
  page,
}) => {
  await startEdit(page);
  await expect(page.getByRole("button", { name: "Open PR" })).toBeDisabled();
  await expect(page.getByRole("button", { name: /^Tasks/ })).toHaveCount(0);

  await page.getByRole("textbox", { name: "Message" }).fill("Raise the fact range");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText('+fact: ">=0.9"')).toBeVisible();
  await page.getByRole("button", { name: "Open PR" }).click();

  await expect(page.getByRole("status").getByText("In review")).toBeVisible();
  await expect(page.getByRole("link", { name: "Review PR" })).toHaveAttribute(
    "href",
    "https://github.com/example/demo/pull/50",
  );

  await page.goto("/projects/demo/settings");
  await expect(page.getByRole("link", { name: "Edit in review: PR #50" })).toBeVisible();
  await page.getByRole("button", { name: "AI edit" }).click();
  await expect(page).toHaveURL(EDIT_URL);
  await expect(page.getByRole("status").getByText("In review")).toBeVisible();
});

test("Pause keeps a draft edit; a prefilled message waits for Send, which resumes it", async ({
  page,
  playwright,
  seededApi,
}) => {
  await startEdit(page);
  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByRole("status").getByText("Draft")).toBeVisible();

  await page.goto("/projects/demo/settings");
  await expect(page.getByRole("link", { name: "Draft edit" })).toBeVisible();

  await refuseConfig(playwright, seededApi, "standard.py: cannot import name 'Plan'");
  await page.goto("/projects/demo");
  await page.getByRole("button", { name: "Fix with AI" }).click();
  await expect(page).toHaveURL(EDIT_URL);
  const field = page.getByRole("textbox", { name: "Message" });
  await expect(field).toHaveValue(/cannot import name 'Plan'/);
  await expect(page.getByRole("status").getByText("Draft")).toBeVisible();
  await field.fill("Fix the import error in standard.py");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("status").getByText("Your turn")).toBeVisible();
  await expect(page).toHaveURL(EDIT_URL);
});

test.describe("on a phone", () => {
  test.use(PHONE);

  test("an AI edit's switch reads Chat | Changes, its diff behind it", async ({ page }) => {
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
