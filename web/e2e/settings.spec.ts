import { expect, test } from "@playwright/test";

// The Settings tab against the seeded API (`scripts/seeded_api.py`): `demo` is paused, merges by rebase, and has one
// workflow file, `standard`.

test("the seeded project's settings show its merge method, its pause state and its workflow", async ({
  page,
}) => {
  await page.goto("/demo/settings");

  await expect(page.getByLabel("Merge method")).toHaveText("rebase");
  await expect(page.getByRole("switch", { name: "Pause project" })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await expect(
    page.getByRole("link", { name: "Edit .fact/project.yaml on GitHub" }),
  ).toHaveAttribute("href", "https://github.com/example/demo/edit/main/.fact/project.yaml");
  await expect(page.getByRole("table", { name: "Stages of standard" })).toContainText("opus");
});
