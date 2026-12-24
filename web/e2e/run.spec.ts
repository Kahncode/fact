import { expect, test } from "./fixtures";
import { runOf, writeArtifact } from "./run-steps";

// The run page against the seeded API (`scripts/seeded_api.py`): `task:seed-loop` ran implement and checks twice
// (its first checks failed), then waited two days for a review. A click on its row in the runs list opens it. The phone's
// scenarios are in `run.narrow.spec.ts`.

test("a run with a loop lists every attempt in its steps table, a row opening its panel", async ({
  page,
}) => {
  await page.goto("/projects/demo/runs");
  await page.getByRole("row").filter({ hasText: "task:seed-loop" }).getByText("Succeeded").click();
  await expect(page).toHaveURL(/\/projects\/demo\/runs\/[^/?]+$/);

  const steps = page.getByRole("table", { name: "Steps" });
  await expect(steps.getByRole("row")).toHaveCount(6); // the header and five attempts
  await steps.getByRole("row").filter({ hasText: "Checks failed" }).click();

  await expect(page).toHaveURL(/[?&]step=/);
  const panel = page.getByRole("complementary", { name: "Step Checks" });
  const attempts = panel.getByRole("tablist", { name: "Attempts" });
  await expect(attempts.getByRole("tab")).toHaveText(["Attempt 1", "Attempt 2"]);
  await expect(panel.getByRole("tab", { name: "Attempt 1" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(panel.getByRole("tabpanel", { name: "Attempt 1" })).toContainText("Checks failed");

  await panel.getByRole("tab", { name: "Attempt 2" }).click();
  await expect(panel.getByRole("tabpanel", { name: "Attempt 2" })).toContainText("Passed");

  await page.reload(); // the open attempt is in the URL
  await expect(page.getByRole("complementary", { name: "Step Checks" })).toBeVisible();
});

test("clicking a node of the run graph opens its side panel", async ({ page }) => {
  await page.goto("/projects/demo/runs");
  await page.getByRole("row").filter({ hasText: "task:seed-loop" }).getByText("Succeeded").click();

  const graph = page.getByRole("region", { name: "Run graph" });
  await expect(graph.getByRole("img", { name: "Checks loops back to Implement" })).toBeAttached();
  await graph.getByRole("button", { name: /^Checks, Passed, 2 attempts/ }).click();

  await expect(page).toHaveURL(/[?&]step=/);
  const panel = page.getByRole("complementary", { name: "Step Checks" });
  await expect(panel.getByRole("tab", { name: "Attempt 2" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

test("an open step splits the page across the window, resizes, and closes on Escape", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto("/projects/demo/runs");
  await page.getByRole("row").filter({ hasText: "task:seed-loop" }).getByText("Succeeded").click();
  await page
    .getByRole("table", { name: "Steps" })
    .getByRole("row")
    .filter({ hasText: "Checks failed" })
    .click();

  const panel = page.getByRole("complementary", { name: "Step Checks" });
  const box = await panel.boundingBox();
  expect(box?.width).toBeGreaterThan(700); // about half of the window, past the page's cap
  expect((box?.x ?? 0) + (box?.width ?? 0)).toBeGreaterThan(1500); // against the window's right edge

  const handle = page.getByRole("separator", { name: "Resize the step panel" });
  const before = Number(await handle.getAttribute("aria-valuenow"));
  await handle.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(handle).toHaveAttribute("aria-valuenow", String(before + 32));
  await page.reload(); // the width is remembered
  await expect(page.getByRole("separator", { name: "Resize the step panel" })).toHaveAttribute(
    "aria-valuenow",
    String(before + 32),
  );

  await page.keyboard.press("Escape");
  await expect(page.getByRole("complementary", { name: "Step Checks" })).toBeHidden();
  await expect(page).not.toHaveURL(/[?&]step=/);
});

for (const width of [390, 1280]) {
  test(`the handoff note is open, above the usage, at ${String(width)} px`, async ({
    page,
    playwright,
    seededApi,
  }) => {
    const request = await playwright.request.newContext({ extraHTTPHeaders: seededApi.service });
    await page.setViewportSize({ width, height: 900 });
    const id = await runOf(page, "task:seed-loop");
    await writeArtifact(request, `runs/${id}/handoff.md`, "The widget is fixed.");
    await page.goto(`/projects/demo/runs/${id}`);

    const note = await page.getByText("The widget is fixed.").boundingBox();
    const usage = await page.getByText("Usage", { exact: true }).boundingBox();
    expect(note?.y).toBeLessThan(usage?.y ?? 0);
    await request.dispose();
  });
}
