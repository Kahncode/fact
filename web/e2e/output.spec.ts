import { expect, test, type APIRequestContext } from "@playwright/test";

import { asService } from "./auth";

// A live step's output against the seeded API (`scripts/seeded_live.py`): `task:seed-live` is running its agent
// step. The scenario appends to its transcript and log as the worker does, and the open panel shows the new output
// without a reload, with the workers' credential (appending is a runner route, never the session cookie's).

async function append(request: APIRequestContext, key: string, text: string) {
  const url = `/api/v1/artifacts/${key}`;
  const size = Number((await request.head(url)).headers()["content-length"]);
  const response = await request.patch(`${url}?offset=${String(size)}`, { data: text });
  expect(response.ok()).toBe(true);
}

test("a running step's transcript and log show appended output without a reload", async ({
  page,
  playwright,
}) => {
  const request = await playwright.request.newContext({ extraHTTPHeaders: asService() });
  await page.goto("/demo/runs");
  await page.getByRole("link", { name: "task:seed-live" }).click();
  await page
    .getByRole("region", { name: "Timeline" })
    .getByRole("group", { name: "Implement" })
    .getByRole("button")
    .click();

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
  const message = {
    type: "assistant",
    parent_tool_use_id: null,
    message: {
      id: "msg_2",
      role: "assistant",
      content: [{ type: "text", text: "The widget is fixed." }],
    },
  };
  await append(request, `${folder}/transcript.jsonl`, JSON.stringify(message) + "\n");
  await expect(output).toContainText("The widget is fixed.");

  await output.getByRole("tab", { name: "log" }).click();
  await expect(output).toContainText("session started");
  await append(request, `${folder}/output.log`, "\u001b[32mall tests passed\u001b[0m\n");
  await expect(output.getByText("all tests passed")).toBeVisible();
  await request.dispose();
});
