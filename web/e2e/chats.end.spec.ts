import { type APIRequestContext, type Page } from "@playwright/test";

import { expect, test, type SeededApi } from "./fixtures";
import { PHONE } from "./phone";
import { appendArtifact, writeArtifact } from "./run-steps";

// A chat's conversation follows its end (docs/spec/ui-chats.md, Planning view), at 1280 and 390 px. The seeded chats
// (`scripts/seeded_chats.py`) are short, so a scenario first records messages in them, as the worker does, with the
// workers' credential.

const TITLE = "Archive old runs"; // answering: its run is open, a turn running
const OTHER = "Rename the queue states";
const LAST = { [TITLE]: "The last word on the runs", [OTHER]: "The last word on the states" };
const LONG = "A line of a long conversation, long enough to fill the window.\n\n".repeat(4);
const STAGE = "plan";

/** Records the agent's `body` in the run's conversation, after what it holds. */
async function say(request: APIRequestContext, runId: string, n: number, body: string) {
  const at = new Date(Date.now() - 60_000 + n * 1000).toISOString();
  const response = await request.put(`/api/v1/runs/${runId}/messages/long${String(n)}`, {
    data: { author_type: "agent", author: "Plan", source: "session", stage_id: STAGE, body, at },
  });
  expect(response.ok()).toBe(true);
}

/** The run of `title`'s chat, its conversation made longer than the window, ending with its last word. */
async function lengthen(request: APIRequestContext, title: keyof typeof LAST) {
  const chats = (await (await request.get("/api/v1/projects/demo/chats")).json()) as {
    title: string;
    run_id: string;
  }[];
  const runId = chats.find((chat) => chat.title === title)?.run_id ?? "";
  for (let n = 0; n < 8; n += 1) await say(request, runId, n, LONG);
  await say(request, runId, 8, LAST[title]);
  return runId;
}

/** Starts the turn's step, as the worker does; what it returns adds text to the reply streamed into the conversation. */
async function startTurn(request: APIRequestContext, runId: string) {
  const key = `runs/${runId}/${STAGE}/1/events.jsonl`;
  const event = (text: string) => `${JSON.stringify({ event: "text_delta", text })}\n`;
  await writeArtifact(request, key, event("Reading the runs.\n\n"));
  const step = await request.post(`/api/v1/runs/${runId}/steps`, {
    data: { stage_id: STAGE, executor: "agent", started_at: new Date().toISOString() },
  });
  expect(step.ok()).toBe(true);
  return (text: string) => appendArtifact(request, key, event(text));
}

const pane = (page: Page) => page.locator("[data-scroll=conversation]");
const place = (page: Page) => pane(page).evaluate((element) => element.scrollTop);
// in the conversation: the list's row says the chat's last message too
const said = (page: Page, text: string | RegExp) =>
  page.getByRole("region", { name: "Conversation" }).getByText(text);
const open = (page: Page, title: string) =>
  page.getByRole("list", { name: "Chats" }).getByRole("button", { name: title }).click();

const service = (api: SeededApi) => ({ extraHTTPHeaders: api.service });

for (const { width, use } of [
  { width: 1280, use: {} },
  { width: 390, use: PHONE },
]) {
  test.describe(`at ${String(width)} px`, () => {
    test.use(use);

    test("a chat opens on its last message, and so does the next one opened", async ({
      page,
      playwright,
      seededApi,
    }) => {
      const request = await playwright.request.newContext(service(seededApi));
      await lengthen(request, TITLE);
      await lengthen(request, OTHER);
      await request.dispose();
      await page.goto("/projects/demo/chats");

      await open(page, TITLE);
      await expect(said(page, LAST[TITLE])).toBeInViewport({ ratio: 1 });
      expect(await place(page)).toBeGreaterThan(0);

      if (width < 1024) await page.getByRole("button", { name: "Back to Chats" }).click();
      await open(page, OTHER);
      await expect(said(page, LAST[OTHER])).toBeInViewport({ ratio: 1 });
    });

    test("a growing reply stays in view at the end, moves nothing once scrolled up, and Send goes back", async ({
      page,
      playwright,
      seededApi,
    }) => {
      const request = await playwright.request.newContext(service(seededApi));
      const runId = await lengthen(request, TITLE);
      await page.goto("/projects/demo/chats");
      await open(page, TITLE);
      await expect(said(page, LAST[TITLE])).toBeInViewport();

      const grow = await startTurn(request, runId);
      await expect(said(page, "Reading the runs.")).toBeInViewport({ ratio: 1 });
      await grow(`${LONG}${LONG}Half of the reply.\n\n`);
      await expect(said(page, "Half of the reply.")).toBeInViewport({ ratio: 1 });
      // the window, then the composer, change height
      const { height } = page.viewportSize() ?? { height: 0 };
      await page.setViewportSize({ width, height: height - 150 });
      await expect(said(page, "Half of the reply.")).toBeInViewport({ ratio: 1 });
      const field = page.getByRole("textbox", { name: "Message" });
      await field.fill("One\nTwo\nThree\nFour\nFive");
      await expect(said(page, "Half of the reply.")).toBeInViewport({ ratio: 1 });

      await pane(page).hover();
      await page.mouse.wheel(0, -500);
      await expect(said(page, "Half of the reply.")).not.toBeInViewport();
      let before = -1; // the wheel's scroll is over once two reads agree
      await expect
        .poll(async () => {
          const [was, now] = [before, await place(page)];
          before = now;
          return now === was;
        })
        .toBe(true);
      await grow(`${LONG}The whole reply.`);
      await expect(said(page, "The whole reply.")).toBeAttached();
      expect(await place(page)).toBe(before);

      // held, so the message stays as sent: what the API answers is not what this shows
      await page.route(/\/session\/messages$/, () => undefined);
      await page.getByRole("button", { name: "Send", exact: true }).click();
      const sent = said(page, /^One\s+Two/);
      await expect(sent).toBeInViewport({ ratio: 1 });
      await request.dispose();
    });
  });
}
