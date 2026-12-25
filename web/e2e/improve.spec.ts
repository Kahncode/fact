import { expect, test } from "./fixtures";

// The Improve tab against the seeded API (`scripts/seeded_improve.py`): `demo` has two benchmark tasks, the first copied
// from `gh:example/demo#1` with four points and a comparison of `verify_tool`'s variants, the experiment `verify_tool`
// with exposed runs in both arms and a report, the ended `session_labels`, and fact's stock scorers.

test("Add task copies a task into a benchmark task and opens its timeline", async ({ page }) => {
  await page.goto("/projects/demo/improve");
  await expect(page).toHaveURL(/\/projects\/demo\/improve\/benchmarks$/);
  const nav = page.getByRole("navigation", { name: "Improve" });
  await expect(nav.getByRole("link", { name: /Benchmarks/ })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const tasks = page.getByRole("table", { name: "Benchmark tasks" });
  await expect(tasks.getByRole("row")).toHaveCount(3);

  await page.getByRole("button", { name: "Add task" }).click();
  const form = page.getByRole("form", { name: "Add task" });
  await form.getByRole("combobox", { name: "Task to copy" }).fill("gh:example/demo#2");
  await form.getByRole("button", { name: "Add task" }).click();

  // the new task's page: no point yet
  await expect(page).toHaveURL(/\/improve\/benchmarks\/fact%3Ademo%2Fbench-3$/);
  await expect(page.getByText("No points yet")).toBeVisible();

  // the seeded task's timeline: its two charts and its points
  await page.goto("/projects/demo/improve/benchmarks");
  await tasks.getByRole("link", { name: "Show the form's settings first" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Show the form's settings first",
  );
  await expect(
    page.getByRole("img", { name: /^Cost per run: the median of each of 4 points/ }),
  ).toBeVisible();
  await expect(page.getByRole("img", { name: /^Machine time per run/ })).toBeVisible();
  const points = page.getByRole("table", { name: "Points" });
  await expect(points.getByRole("row")).toHaveCount(5);
  await page.getByRole("button", { name: "verify_tool: variants" }).click();
  await expect(points.getByRole("row")).toHaveCount(3);
  await expect(points).toContainText("tool");
});

test("an experiment's page shows its latest report", async ({ page }) => {
  await page.goto("/projects/demo/improve/experiments");
  const experiments = page.getByRole("table", { name: "Experiments" });
  await expect(experiments).toContainText("session_labels");
  await experiments.getByRole("link", { name: "verify_tool" }).click();

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("verify_tool");
  const report = page.getByRole("region", { name: "Latest report" });
  await expect(report).toContainText("Too early to call");
  await expect(report.getByRole("heading", { name: "Recommendation" })).toBeVisible();
  await expect(page.getByRole("region", { name: "By arm" })).toBeVisible();
});
