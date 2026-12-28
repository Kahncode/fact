import { expect, test } from "./fixtures";

// The Settings tab against the seeded API (`scripts/seeded_api.py`): `demo` is paused and has one workflow,
// `standard`.

test("the seeded project's settings show its pause state, its workflow and where to edit them", async ({
  page,
}) => {
  await page.goto("/projects/demo/settings");

  const danger = page.getByRole("region", { name: "Danger zone" });
  await expect(danger.getByRole("button", { name: "Resume project" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Edit .fact/project.yaml on GitHub" }),
  ).toHaveAttribute("href", "https://github.com/example/demo/edit/main/.fact/project.yaml");
  const workflows = page.getByRole("region", { name: "Workflows" });
  await expect(
    workflows.getByRole("listitem", { name: "standard" }).getByRole("link"),
  ).toHaveAttribute(
    "href",
    "https://github.com/example/demo/blob/main/.fact/workflows/standard.yaml",
  );
});

test("a repository's row lists the setup checks that need a person, each with its GitHub page", async ({
  page,
}) => {
  await page.goto("/projects/demo/settings");

  const repository = page
    .getByRole("region", { name: "Repositories" })
    .getByRole("listitem", { name: "example/demo", exact: true });
  const access = repository.getByRole("listitem", { name: "GitHub App access" });
  await expect(access.getByRole("link", { name: /Open on GitHub/ })).toHaveAttribute(
    "href",
    "https://github.com/example/demo/settings/installations",
  );
  await expect(repository.getByRole("listitem", { name: "Default branch rules" })).toBeVisible();
});
