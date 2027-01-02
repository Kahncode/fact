import { expect, test } from "./fixtures";
import { appendArtifact } from "./run-steps";

// A live step's output against the seeded API (`scripts/seeded_live.py`): `fact:demo/seed-live` is running its agent
// step. The scenario writes its transcript (fact's events) and log again, longer, as the worker does, and the open
// panel shows the new output without a reload, with the workers' credential (writing is a runner route, never the
// session cookie's).

test("a running step's transcript and log show appended output without a reload", async ({
  page,
  playwright,
  seededApi,
}) => {
  const request = await playwright.request.newContext({ extraHTTPHeaders: seededApi.service });
  await page.goto("/projects/demo/runs");
  await page.getByRole("row").filter({ hasText: "demo/seed-live" }).getByText("Implement").click();
  await page.getByRole("table", { name: "Steps" }).getByRole("row").nth(1).click();

  const output = page.getByRole("complementary", { name: "Step Implement" }).getByRole("region", {
    name: "Output",
  });
  await expect(output.getByRole("tab", { name: "transcript" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(output).toContainText("Reading the widget.");

  const runId = new URL(page.url()).pathname.split("/").at(-1) ?? "";
  const folder = `runs/${runId}/implement/1`;
  const message = { event: "message", role: "assistant", text: "The widget is fixed." };
  await appendArtifact(request, `${folder}/events.jsonl`, JSON.stringify(message) + "\n");
  await expect(output).toContainText("The widget is fixed.");

  await output.getByRole("tab", { name: "log" }).click();
  await expect(output).toContainText("session started");
  await appendArtifact(request, `${folder}/output.log`, "\u001b[32mall tests passed\u001b[0m\n");
  await expect(output.getByText("all tests passed")).toBeVisible();
  await request.dispose();
});
