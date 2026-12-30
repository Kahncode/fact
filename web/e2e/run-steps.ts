import { type APIRequestContext, type Page } from "@playwright/test";

import { expect } from "./fixtures";

// What the run page's scenarios share: how far a page scrolls sideways, opening a seeded run, and what a worker writes
// (an artifact, a step's fields), sent with the workers' credential.

/** How many pixels the page scrolls sideways as a whole: 0 when it does not. */
export function sideways(page: Page) {
  return page.evaluate<number>(
    "document.documentElement.scrollWidth - document.documentElement.clientWidth",
  );
}

/** The id of a seeded task's newest run. */
export async function runOf(page: Page, taskKey: string): Promise<string> {
  const response = await page.request.get("/api/v1/projects/demo/runs", {
    params: { task_key: taskKey },
  });
  const [run] = (await response.json()) as { id: string }[];
  if (!run) throw new Error(`no run of ${taskKey}`);
  return run.id;
}

/** Writes an artifact whole again with `text` added at its end, as a worker's live upload does. */
export async function appendArtifact(request: APIRequestContext, key: string, text: string) {
  const held = await request.get(`/api/v1/artifacts/${key}`);
  expect(held.ok()).toBe(true);
  await writeArtifact(request, key, (await held.text()) + text);
}

/** Saves a run's handoff note, as its worker does at its end. */
export async function writeHandoffNote(request: APIRequestContext, runId: string, note: string) {
  const response = await request.patch(`/api/v1/runs/${runId}`, { data: { handoff_note: note } });
  expect(response.ok()).toBe(true);
}

/** Writes an artifact whole, as a worker does. */
export async function writeArtifact(request: APIRequestContext, key: string, text: string) {
  const response = await request.put(`/api/v1/artifacts/${key}`, { data: text });
  expect(response.ok()).toBe(true);
}
