import { expect, test } from "./fixtures";

// The Improve tab against the seeded API (`scripts/seeded_improve.py`): `demo` has two benchmark tasks, the first copied
// from `gh:example/demo#1` with four versions of results and a comparison of `verify_tool`'s variants, the experiment `verify_tool`
// with exposed runs in both arms and a report, the ended `session_labels`, and fact's stock scorers.

test("Add task copies a task into a benchmark task and opens it", async ({ page }) => {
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
  // the picker finds only a done task that fact ran: #5, and not #1, open
  const picker = form.getByRole("combobox", { name: "Task to copy" });
  await picker.fill("tasks page");
  await expect(form.getByText("No match")).toBeVisible();
  await picker.fill("last tab");
  await form.getByRole("option", { name: /Remember the last tab/ }).click();
  await expect(picker).toHaveValue("gh:example/demo#5");
  await form.getByRole("button", { name: "Add task" }).click();

  // the new task's page: no run yet
  await expect(page).toHaveURL(/\/improve\/benchmarks\/fact%3Ademo%2Fbench-3$/);
  await expect(page.getByText("No runs yet")).toBeVisible();

  // the seeded task's results: a chart per measure, the history they number, then its runs and its text
  await page.goto("/projects/demo/improve/benchmarks");
  await tasks.getByRole("link", { name: "Show the form's settings first" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Show the form's settings first",
  );
  for (const name of [/^Succeeded, oldest first/, /^Cost, oldest/, /^Machine time, oldest/]) {
    await expect(page.getByRole("img", { name })).toBeVisible();
  }
  const history = page.getByRole("table", { name: "History" });
  await expect(history.getByRole("row")).toHaveCount(5);
  await expect(history).toContainText("Workflow changed");
  await page.getByRole("button", { name: "verify_tool", exact: true }).click();
  await expect(history.getByRole("row")).toHaveCount(3);
  await expect(history).toContainText("tool");
  await page.getByRole("tab", { name: "Runs 12" }).click();
  await expect(page.getByRole("table", { name: "Runs" }).getByRole("row")).toHaveCount(13);
  await page.getByRole("tab", { name: "Task" }).click();
  await expect(page.getByRole("region", { name: "Description, as copied" })).toBeVisible();
});

test("an experiment's page shows its latest report", async ({ page }) => {
  await page.goto("/projects/demo/improve/experiments");
  const experiments = page.getByRole("table", { name: "Experiments" });
  await expect(experiments).toContainText("session_labels");
  await experiments.getByRole("link", { name: "verify_tool" }).click();

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("verify_tool");
  const report = page.getByRole("region", { name: "Latest report" });
  await expect(report).toContainText("Too early to call");
  await report.getByRole("button", { name: "Read the report" }).click();
  await expect(report.getByRole("heading", { name: "Recommendation" })).toBeVisible();
  await expect(page.getByRole("region", { name: "By arm" })).toBeVisible();
});
