import { type Locator, type Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { PHONE, sheet } from "./phone";
import { runOf, sideways, writeArtifact } from "./run-steps";

// A step's output on a phone (docs/spec/ui-runs.md, On a narrow window), `task:seed-live`'s agent step: its tabs behind
// one button, the errors stepped through from the bottom of the window, and long lines scrolling in their own box.

test.use(PHONE);

const LONG = "y".repeat(300);
const DIFF = `@@ -1,2 +1,2 @@\n def widget():\n-    return 0\n+    return "${LONG}"\n`;

async function openStep(page: Page, id: string) {
  await page.goto(`/projects/demo/runs/${id}`);
  await page.getByRole("list", { name: "Steps" }).getByRole("button").first().click();
  return page.getByRole("main", { name: "Step Implement" });
}

async function pickTab(page: Page, name: RegExp) {
  await page.getByRole("button", { name: /^Output: / }).click();
  await sheet(page, "Output").getByRole("button", { name }).click();
}

/** Whether `text`'s own box, or one around it inside the page, scrolls it sideways. */
function scrollsInItsBox(text: Locator) {
  return text.evaluate((element) => {
    for (let box: Element | null = element; box && box !== document.body; box = box.parentElement)
      if (
        box.scrollWidth > box.clientWidth &&
        ["auto", "scroll"].includes(getComputedStyle(box).overflowX)
      )
        return true;
    return false;
  });
}

test("every tab is behind one button, and a long log or diff line scrolls in its box", async ({
  page,
  playwright,
  seededApi,
}) => {
  const request = await playwright.request.newContext({ extraHTTPHeaders: seededApi.service });
  const id = await runOf(page, "task:seed-live");
  const folder = `runs/${id}/implement/1`;
  const file = { repo: "example/demo", path: "src/widget.py", status: "M", added: 1, removed: 1 };
  await writeArtifact(
    request,
    `${folder}/changes.json`,
    JSON.stringify({ files: [{ ...file, diff: DIFF }] }),
  );
  const run = (await (await request.get(`/api/v1/runs/${id}`)).json()) as {
    steps: { id: string }[];
  };
  const patched = await request.patch(`/api/v1/steps/${run.steps[0]?.id ?? ""}`, {
    data: { changes_ref: `${folder}/changes.json` },
  });
  expect(patched.ok()).toBe(true);

  const step = await openStep(page, id);
  await page.getByRole("button", { name: "Output: Transcript" }).click();
  await expect(sheet(page, "Output").getByRole("button")).toHaveText([
    /^Instructions/,
    /^Transcript/,
    /^Log/,
    /^Files edited/,
  ]);
  await sheet(page, "Output")
    .getByRole("button", { name: /^Files edited/ })
    .click();
  await step.getByRole("button", { name: /src\/widget\.py/ }).click();
  const added = step.getByText(`+    return "${LONG}"`);
  await expect(added).toBeVisible();
  expect(await scrollsInItsBox(added)).toBe(true);
  expect(await sideways(page)).toBeLessThanOrEqual(0);

  const log = `${folder}/output.log`;
  const size = Number((await request.head(`/api/v1/artifacts/${log}`)).headers()["content-length"]);
  await request.patch(`/api/v1/artifacts/${log}?offset=${String(size)}`, { data: `${LONG}\n` });
  await pickTab(page, /^Log/);
  const line = step.getByText(LONG);
  await expect(line).toBeVisible();
  expect(await scrollsInItsBox(line)).toBe(true);
  expect(await sideways(page)).toBeLessThanOrEqual(0);
  await request.dispose();
});

test("the error stepper is docked at the bottom and opens the line an error is folded in", async ({
  page,
}) => {
  const step = await openStep(page, await runOf(page, "task:seed-live"));
  const stepper = step.getByRole("group", { name: "Errors" });
  await expect(stepper).toHaveText(/2 errors/);
  const box = await stepper.boundingBox();
  expect(Math.abs((box?.y ?? 0) + (box?.height ?? 0) - PHONE.viewport.height)).toBeLessThan(2);

  const failed = step.locator('[data-highlight="error"]');
  await stepper.getByRole("button", { name: "Next error" }).click();
  await expect(failed).toContainText("Usage limit reached");
  await stepper.getByRole("button", { name: "Next error" }).click();
  await expect(failed).toContainText("uv run pytest");
  await expect(failed.getByText("1 failed", { exact: true })).toBeVisible();
});
