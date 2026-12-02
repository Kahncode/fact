import { expect, test } from "@playwright/test";

// The onboarding view against the seeded API (`scripts/seeded_api.py`): `widgets` is onboarding, its run in `_factory`
// waiting at `configure`. The stand-in for Temporal answers the gate as the workflow would and starts the next stage.

test("the configure gate is answered in the onboarding view, and the run moves on", async ({
  page,
}) => {
  await page.goto("/projects");
  const row = page.getByRole("row", { name: /widgets/ });
  await expect(row).toContainText("Onboarding");
  await row.getByRole("link", { name: "widgets" }).click();
  await expect(page).toHaveURL(/\/projects\/widgets\/onboarding$/);

  const stages = page.getByRole("navigation", { name: "Onboarding stages" });
  await expect(stages.getByRole("listitem", { name: /^Detect: Done/ })).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Configure: Current/ })).toBeVisible();
  await expect(page.getByText("paid by the factory")).toBeVisible();
  await expect(page.getByRole("link", { name: /its page in _factory/ })).toBeVisible();

  const card = page.getByRole("region", { name: "Needs you" });
  await expect(card).toContainText("Configure widgets");
  await card.getByLabel("Your answer").fill("one repository, GitHub issues");
  await card.getByRole("button", { name: /Approve/ }).click();

  await expect(stages.getByRole("listitem", { name: /^Configure: Done/ })).toBeVisible();
  await expect(stages.getByRole("listitem", { name: /^Scaffold: Current/ })).toBeVisible();
  await expect(card).toHaveCount(0);
});
