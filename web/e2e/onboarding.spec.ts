import { expect, test } from "./fixtures";

// The onboarding view against the seeded API (`scripts/seeded_api.py`): `widgets` is onboarding, its run in `_factory`
// waiting at `review`. The stand-in for Temporal answers the gate as the workflow would and starts the next stage.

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

  const card = page.getByRole("region", { name: "Needs you" });
  await expect(card).toContainText("Review widgets's .fact/");
  await card.getByLabel("Note (optional)").fill("looks right");
  await card.getByRole("button", { name: /Approve/ }).click();

  await expect(stages.getByRole("listitem", { name: /^Review \.fact\/: Done/ })).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Onboarding PR: Current/ })).toBeVisible();
  await expect(card).toHaveCount(0);
});
