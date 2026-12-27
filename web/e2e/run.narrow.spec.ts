import { type Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { PHONE, sheet } from "./phone";
import { runOf, sideways, writeArtifact } from "./run-steps";
import { THEMES, withSystemTheme } from "./theme-helpers";

// The run page on a phone (docs/spec/ui-runs.md, On a narrow window) against the seeded API: one column that never
// scrolls sideways, the steps first, a step full screen, what the run left above what it used, and the run's actions.

test.use(PHONE);

const steps = (page: Page) => page.getByRole("list", { name: "Steps" });

for (const theme of THEMES) {
  test(`a running, a failed and a finished run fit the window (${theme})`, async ({
    page,
    playwright,
    seededApi,
  }) => {
    const request = await playwright.request.newContext({ extraHTTPHeaders: seededApi.service });
    const errors = await withSystemTheme(page, theme);
    const finished = await runOf(page, "task:seed-loop");
    await writeArtifact(request, `runs/${finished}/handoff.md`, `Read from ${"x".repeat(200)}`);
    for (const id of [
      await runOf(page, "task:seed-live"),
      await runOf(page, "task:seed-failed"),
      finished,
    ]) {
      await page.goto(`/projects/demo/runs/${id}`);
      const details = page.locator("details").filter({ has: page.getByText("Details") });
      // by the keyboard: the sections above it load on their own, and one drawn in the middle of a click moves the card
      // from under the pointer, which then opens nothing
      await details.locator("summary").press("Enter");
      await expect(details.getByText(id)).toBeVisible();
      expect(await sideways(page)).toBeLessThanOrEqual(0);
    }
    await expect(page.getByText(/^Read from x+$/)).toBeVisible();
    expect(await sideways(page)).toBeLessThanOrEqual(0); // the note is its own request, drawn after the rest
    expect(errors).toEqual([]);
    await request.dispose();
  });
}

test("the steps come first, one row per attempt, and the graph is one tap away", async ({
  page,
}) => {
  await page.goto(`/projects/demo/runs/${await runOf(page, "task:seed-loop")}`);
  await expect(steps(page).getByRole("button")).toHaveText([
    /Implement.*Passed.*12m 00s/,
    /Checks.*Checks failed.*3m 00s/,
    /Implement.*Passed.*9m 00s.*attempt 2/,
    /Checks.*Passed.*3m 00s.*attempt 2/,
    /Wait for review.*Passed.*2d 0h/,
  ]);
  const graph = page.getByRole("region", { name: "Run graph" });
  await expect(graph).toHaveCount(0);

  await page.getByRole("button", { name: "Graph", exact: true }).click();
  await expect(steps(page)).toHaveCount(0);
  // the canvas opens on it, by the keyboard: it pans as it opens, and Playwright's click, finding the node unstable,
  // scrolls the canvas to it, which React Flow undoes, moving the node from under the pointer
  await graph.getByRole("button", { name: /^Wait for review, Passed/ }).press("Enter");
  await expect(page.getByRole("main", { name: "Step Wait for review" })).toBeVisible();
});

test("a step opens full screen, its URL reopens it, and Back returns to the run as it was", async ({
  page,
}) => {
  await page.goto(`/projects/demo/runs/${await runOf(page, "task:seed-loop")}`);
  await steps(page).getByRole("button").filter({ hasText: "Checks failed" }).click();

  const step = page.getByRole("main", { name: "Step Checks" });
  await expect(step).toContainText("Checks failed");
  await expect(steps(page)).toBeHidden();
  await expect(page.getByRole("navigation", { name: "Project" })).toBeHidden(); // no bottom bar
  await expect(page).toHaveURL(/[?&]step=/);

  await step.getByRole("button", { name: "Attempt 1 of 2" }).click();
  await sheet(page, "Attempts")
    .getByRole("button", { name: /^Attempt 2/ })
    .click();
  await expect(step).toContainText("Passed");
  await page.reload();
  await expect(step.getByRole("button", { name: "Attempt 2 of 2" })).toBeVisible();

  // one Back leaves the step, whichever attempts it went through
  await page
    .getByRole("banner")
    .getByRole("button", { name: /^Back to/ })
    .click();
  await expect(steps(page)).toBeVisible();
  await expect(page).not.toHaveURL(/[?&]step=/);
});

test("the run's actions open their forms inside the window", async ({ page }) => {
  await page.goto(`/projects/demo/runs/${await runOf(page, "task:seed-live")}`);
  await page.getByRole("button", { name: "Add instruction" }).click();
  const instruction = page.getByRole("form", { name: "Add instruction" });
  await instruction.getByRole("textbox").fill("Keep the field names.");
  await expect(instruction.getByRole("button", { name: "Send instruction" })).toBeEnabled();
  expect(await sideways(page)).toBeLessThanOrEqual(0);
  await instruction.getByRole("button", { name: "Cancel" }).click();

  await page.getByRole("button", { name: "More actions" }).click();
  await sheet(page, "More actions").getByRole("button", { name: "Stop" }).click();
  const stop = page.getByRole("form", { name: "Stop run" });
  await stop.getByRole("textbox").fill("Not needed.");
  await expect(stop.getByRole("button", { name: "Stop run" })).toBeEnabled();
  expect(await sideways(page)).toBeLessThanOrEqual(0);
});

test("Run now opens its form inside the window on a failed run", async ({ page }) => {
  const id = await runOf(page, "task:seed-failed");
  // the failed run's task is not on the tracker: its page reads a mirrored one's, with this run as its newest
  const task = await page.request.get(
    `/api/v1/projects/demo/tasks/${encodeURIComponent("gh:example/demo#1")}`,
  );
  const run: unknown = await (await page.request.get(`/api/v1/runs/${id}`)).json();
  const json: unknown = { ...((await task.json()) as object), runs: [run] };
  await page.route(/\/tasks\/task(:|%3A)seed-failed$/, (route) => route.fulfill({ json }));
  await page.goto(`/projects/demo/runs/${id}`);

  await page.getByRole("button", { name: "Run now" }).click();
  const form = page.getByRole("form", { name: "Run now" });
  await form.getByRole("textbox").fill("The flaky test is fixed.");
  await expect(form.getByRole("button", { name: "Start" })).toBeEnabled();
  expect(await sideways(page)).toBeLessThanOrEqual(0);
});
