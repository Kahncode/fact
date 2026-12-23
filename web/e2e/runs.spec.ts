import { expect, test } from "./fixtures";

// The Runs page against the seeded API (`scripts/seeded_api.py`): two failed runs, two succeeded, two running, and
// nine finished runs of the workflow's history (`scripts/seeded_history.py`), none failed, and the chats' four planning
// runs (`scripts/seeded_chats.py`), three going and a draft, on older days, and the Improve tab's dry runs four months
// back (`scripts/seeded_improve.py`): twelve benchmark runs, one failed, a scoring run and an experiment's
// built-in analysis.

test("the runs list filtered to failed runs shows only those, and the filter stays in the URL", async ({
  page,
}) => {
  await page.goto("/projects/demo/runs");
  const table = page.getByRole("table", { name: "Runs" });
  await expect(table.getByRole("row")).toHaveCount(34); // the header and thirty-three runs
  await expect(table.getByRole("row").nth(1)).toContainText("task:seed-live"); // in progress first, newest first

  await page.getByLabel("Outcome").selectOption("failed");

  await expect(page).toHaveURL(/[?&]outcome=failed/);
  await expect(table.getByRole("row")).toHaveCount(4);
  await expect(table).toContainText("task:seed-failed");
  await expect(table).toContainText("task:seed-failed-again");
  await expect(table).not.toContainText("task:seed-passed");

  await page.reload();
  await expect(page.getByLabel("Outcome")).toHaveValue("failed");
  await expect(table.getByRole("row")).toHaveCount(4);
});
