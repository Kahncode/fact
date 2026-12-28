import { expect, test } from "./fixtures";

// The Improve tab against the seeded API (`scripts/seeded_improve.py`): `demo` has two benchmark tasks, the first copied
// from `gh:example/demo#1` with four versions of results, the experiment `verify_tool`
// with exposed runs in both arms and a report, the ended `session_labels`, four comparisons, and fact's stock scorers,
// `code_quality` with a reason per live run and `diff_shape` with two scores.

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
  await page.getByRole("tab", { name: "Runs 8" }).click();
  await expect(page.getByRole("table", { name: "Runs" }).getByRole("row")).toHaveCount(9);
  await page.getByRole("tab", { name: "Task" }).click();
  await expect(page.getByRole("region", { name: "Description, as copied" })).toBeVisible();
});

test("a comparison starts from an experiment, its numbers the API's, and is stopped", async ({
  page,
}) => {
  await page.goto("/projects/demo/improve/experiments/verify_tool");
  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("button", { name: "Compare" }).click();
  const form = page.getByRole("form", { name: "New comparison" });
  await expect(form.getByRole("combobox", { name: "Variant of setup 2" })).toHaveValue("tool");
  await form.getByRole("checkbox", { name: "Rename the seeded runs" }).check();
  await expect(form.getByRole("button", { name: "Start 4 runs" })).toBeEnabled();
  await form.getByRole("textbox", { name: "Runs each" }).fill("3");
  await form.getByRole("button", { name: "Start 6 runs" }).click();

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("tool against default");
  await page.getByRole("button", { name: "Stop comparison" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Stop comparison" }).click();
  await expect(page.getByText("Stopped", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "More actions" }).click();
  await expect(page.getByRole("button", { name: "Compare again" })).toBeEnabled();
  await page.getByRole("link", { name: /Comparisons/ }).click();
  const rows = page.getByRole("table", { name: "Comparisons" }).getByRole("row");
  await expect(rows).toHaveCount(6); // the seed's four and this one
  await expect(rows.nth(1)).toContainText("Stopped");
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

test("a scorer opens from its row, its score and order kept in the URL, and a run from its own", async ({
  page,
}) => {
  await page.goto("/projects/demo/improve/scorers");
  await page
    .getByRole("table", { name: "Scorers" })
    .getByRole("link", { name: "diff_shape" })
    .click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("diff_shape");
  await page.getByRole("button", { name: "Score: Files touched" }).click();
  await page.getByRole("menuitemradio", { name: "Lines changed" }).click();
  await page.getByRole("button", { name: "Lowest" }).click();
  await expect(page).toHaveURL(/\/improve\/scorers\/diff_shape\?score=lines_changed&order=lowest$/);

  await page.reload();
  await expect(page.getByRole("img", { name: /^Lines changed, oldest first/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Lowest" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const runs = page.getByRole("table", { name: "Scored runs" });
  await runs.getByRole("row").nth(1).getByRole("cell").last().click();
  await expect(page).toHaveURL(/\/projects\/demo\/runs\/[^/]+$/);
});
