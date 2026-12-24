import { expect, test } from "./fixtures";

// Settings' Runners section against the seeded API (`scripts/seeded_runners.py`): `demo`'s pool `local` has the runners
// `kryopc` (Docker, holding the run waiting at the gate), `studio-mac` (Local) and `old-laptop` (Disconnected), and a
// token never used. Connect a runner makes a new token, and a heartbeat sent with it, as the runner's first, turns it Connected.

test("each runner shows how it runs the pool, its runs, version and state; Remove takes it off", async ({
  page,
}) => {
  await page.goto("/projects/demo/settings");

  const pool = page.getByRole("region", { name: "Pool local" });
  await expect(pool).toContainText("2 runners connected");
  const kryopc = pool.getByRole("row").filter({ hasText: "kryopc" });
  await expect(kryopc).toContainText("Docker");
  await expect(kryopc).toContainText("0.15.0");
  await expect(kryopc.getByRole("link")).toHaveCount(1);
  const studio = pool.getByRole("row").filter({ hasText: "studio-mac" });
  await expect(studio).toContainText("Local");
  await expect(studio).toContainText("Connected");
  await expect(pool.getByRole("row").filter({ hasText: "old-laptop" })).toContainText(
    "Disconnected",
  );
  await expect(pool.getByRole("row").filter({ hasText: "Waiting to connect" })).toContainText(
    "Runner 4",
  );

  await studio.getByRole("button", { name: "Remove" }).click();

  await expect(studio).toHaveCount(0);
  await expect(pool).toContainText("1 runner connected");
});

test("Connect a runner turns Connected at the runner's first heartbeat", async ({
  page,
  playwright,
  seededApi,
}) => {
  await page.goto("/projects/demo/settings");
  await page
    .getByRole("region", { name: "Pool local" })
    .getByRole("button", { name: "Connect a runner" })
    .click();

  const panel = page.getByRole("region", { name: "Connect a runner to demo / local" });
  const command = panel.getByLabel("The command", { exact: true });
  await expect(command).toContainText("fact runner join");
  const token = /--token (\S+)/.exec((await command.textContent()) ?? "")?.[1] ?? "";
  expect(token).toMatch(/^fact_pool_/);
  await expect(panel.getByRole("status")).toContainText("Waiting for your runner to connect");

  const runner = await playwright.request.newContext({
    extraHTTPHeaders: {
      ...seededApi.route,
      Authorization: `Bearer ${token}`,
      "X-Fact-Machine-Id": "new-pc",
    },
  });
  const beat = await runner.put("/api/v1/runner/heartbeat", {
    data: { machine_id: "new-pc", pools: [{ pool: "demo/local", slots: 1, free: 1 }] },
  });
  expect(beat.ok()).toBe(true);

  // the heartbeat's hint refetches the pools at the end of a 5 second window (`src/lib/refresh-times.ts`)
  await expect(panel.getByRole("status")).toHaveText("Connected: new-pc, 1 slot.", {
    timeout: 15_000,
  });
});
