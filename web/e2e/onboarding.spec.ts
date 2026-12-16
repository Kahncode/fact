import { expect, test } from "./fixtures";

// The onboarding view against the seeded API (`scripts/seeded_api.py`): `widgets` is onboarding, its run in `_factory`
// waiting at `review`, its `connect` gate open beside. The stand-in for Temporal answers the gate as the workflow would and starts the next stage.

test("the review gate is answered in the onboarding view, and the run moves on", async ({
  page,
}) => {
  await page.goto("/projects");
  const row = page.getByRole("row", { name: /widgets/ });
  await expect(row).toContainText("Onboarding");
  await row.getByRole("link", { name: "widgets" }).click();
  await expect(page).toHaveURL(/\/projects\/widgets\/onboarding$/);

  const stages = page.getByRole("navigation", { name: "Onboarding stages" });
  await expect(
    stages.getByRole("listitem", { name: /^Detect the repository: Done/ }),
  ).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Review \.fact\/: Current/ })).toBeVisible();
  // New project asks the choices: there is no Configure stage
  await expect(stages.getByRole("listitem", { name: /^Configure/ })).toHaveCount(0);
  await expect(page.getByText("paid by the factory")).toBeVisible();
  await expect(page.getByRole("link", { name: /its page in _factory/ })).toBeVisible();

  // the gate carries what `fact-scaffold` writes in an empty home: `project.yaml` extending the stock, and `repo.yaml`
  const onboarding = (await (
    await page.request.get("/api/v1/projects/widgets/onboarding")
  ).json()) as {
    run: { id: string };
  };
  const run = (await (await page.request.get(`/api/v1/runs/${onboarding.run.id}`)).json()) as {
    steps: { stage_id: string; outputs?: { details?: { written?: string[]; diff?: string } } }[];
  };
  const details = run.steps.find((step) => step.stage_id === "review")?.outputs?.details;
  expect(details?.written).toEqual([".fact/project.yaml", ".fact/repo.yaml"]);
  expect(details?.diff).toContain("+extends: stock");

  // the review gate's own card: Open PR, Request changes (a note needed) and Stop, none saying approve or decline
  const card = page.getByRole("region", { name: "Needs you" });
  await expect(card).toContainText("Review the config fact wrote for this project.");
  await expect(card).not.toContainText(/approve|reject|decline/i);
  const changes = card.getByRole("button", { name: "Request changes" });
  await expect(changes).toBeDisabled();
  await expect(card.getByRole("button", { name: /^Stop/ })).toBeEnabled();
  await card.getByLabel("What should change?").fill("lint is pnpm lint");
  await expect(changes).toBeEnabled();
  await card.getByLabel("What should change?").fill("");
  await card.getByRole("button", { name: /Open PR/ }).click();

  await expect(stages.getByRole("listitem", { name: /^Review \.fact\/: Done/ })).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Onboarding PR: Current/ })).toBeVisible();
  await expect(card).toHaveCount(0);
});

test("the connect gate's card in the Inbox opens the onboarding view and is answered by Connect later", async ({
  page,
}) => {
  const items = (await (
    await page.request.get("/api/v1/notifications?project=_factory")
  ).json()) as { items: { id: number; dedupe_key: string }[] };
  const connect = items.items.find((item) => item.dedupe_key.endsWith(":gate:connect-1"));
  expect(connect).toBeDefined();
  await page.goto(`/projects/_factory/inbox?item=${String(connect?.id)}`);

  const card = page
    .getByRole("complementary", { name: "Inbox item" })
    .getByRole("region", { name: "Needs you" });
  await expect(card).toContainText("This project needs a machine to run its tasks.");
  await expect(card).not.toContainText(/approve|reject|decline/i);
  await expect(card.getByRole("textbox")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Connect later" })).toBeEnabled();
  await card.getByRole("link", { name: /Connect a runner/ }).click();
  await expect(page).toHaveURL(/\/projects\/widgets\/onboarding$/);

  await page.goto(`/projects/_factory/inbox?item=${String(connect?.id)}`);
  await card.getByRole("button", { name: "Connect later" }).click();
  // answering it ends its step, which resolves its item
  await expect
    .poll(async () => {
      const item = (await (
        await page.request.get(`/api/v1/notifications/${String(connect?.id)}`)
      ).json()) as { resolved_at: string | null };
      return item.resolved_at;
    })
    .not.toBeNull();
});
