import { expect, test as setup } from "@playwright/test";

import { asService, STORAGE_STATE } from "./auth";

// Sign in as `fact dev` does: ask the API for a one-time code, open its sign-in link, keep the session cookie.
setup("sign in through the one-time link", async ({ page, playwright }) => {
  const api = await playwright.request.newContext({ extraHTTPHeaders: asService() });
  const issued = await api.post("/api/v1/auth/local/codes");
  expect(issued.ok()).toBe(true);
  const { path } = (await issued.json()) as { path: string };
  await api.dispose();

  await page.goto(path);
  // Home: its inbox opens its first item, `?item=<id>`
  await expect(page).toHaveURL(/\/(\?item=\d+)?$/);
  await page.context().storageState({ path: STORAGE_STATE });
});
