import { expect, test } from "@playwright/test";

// Projects and New project against the seeded API (`scripts/seeded_api.py`): `demo` has six runs, two failed; its
// fake GitHub App also reaches `example/shop` and `example/no-config`. The API registers the factory project,
// `_factory`, itself. Creating a project is in `new-project.spec.ts`, as it starts a run.

test("the projects list shows each project's state and numbers of the last 7 days", async ({
  page,
}) => {
  await page.goto("/projects");

  const demo = page.getByRole("row", { name: /demo/ });
  await expect(demo).toContainText("Paused");
  // the seeded runs: two of the six failed, the change set is still open
  await expect(demo.getByRole("cell").nth(5)).toHaveText("2");
  await expect(page.getByRole("button", { name: /^Paused/ })).toContainText("1");
  await expect(page.getByRole("row", { name: /_factory/ })).toContainText("Active");
});
