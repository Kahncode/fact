import { expect, test } from "@playwright/test";

// The Settings tab against the seeded API (`scripts/seeded_api.py`): `demo` is paused and has one workflow,
// `standard`, whose change set merges by rebase.

test("the seeded project's settings show its pause state and its workflow with its merge method", async ({
  page,
}) => {
  await page.goto("/projects/demo/settings");

  const ship = page.getByRole("region", { name: "Change set ship" });
  await expect(ship.getByLabel("Merge method")).toHaveText("rebase");
  const danger = page.getByRole("region", { name: "Danger zone" });
  await expect(danger.getByRole("button", { name: "Resume project" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Edit .fact/project.yaml on GitHub" }),
  ).toHaveAttribute("href", "https://github.com/example/demo/edit/main/.fact/project.yaml");
  await expect(page.getByRole("table", { name: "Stages of standard" })).toContainText("implement");
});

test("each repository has its Repository setup section, advice only, in place of the old buttons", async ({
  page,
}) => {
  await page.goto("/projects/demo/settings");

  const setup = page.getByRole("region", { name: "Repository setup · example/demo" });
  const access = setup.getByRole("listitem", { name: "GitHub App access" });
  await expect(access.getByRole("link", { name: /Open on GitHub/ })).toHaveAttribute(
    "href",
    "https://github.com/example/demo/settings/installations",
  );
  await expect(setup.getByRole("listitem", { name: "Default branch rules" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Check GitHub access" })).toHaveCount(0);
});
