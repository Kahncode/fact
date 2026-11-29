import { expect, test } from "@playwright/test";

// The Settings tab against the seeded API (`scripts/seeded_api.py`): `demo` is paused, merges by rebase, and has one
// workflow file, `standard`.

test("the seeded project's settings show its merge method, its pause state and its workflow", async ({
  page,
}) => {
  await page.goto("/demo/settings");

  await expect(page.getByLabel("Merge method")).toHaveText("rebase");
  const danger = page.getByRole("region", { name: "Danger zone" });
  await expect(danger.getByRole("button", { name: "Resume project" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Edit .fact/project.yaml on GitHub" }),
  ).toHaveAttribute("href", "https://github.com/example/demo/edit/main/.fact/project.yaml");
  await expect(page.getByRole("table", { name: "Stages of standard" })).toContainText("opus");
});
