import { expect, test } from "./fixtures";
import { background, RAISED, screenshot, SUNKEN, THEMES, withSystemTheme } from "./theme-helpers";

// The run graph, a step's log and filed tasks, and the Insights charts in both themes (as `themes.spec.ts`).

for (const theme of THEMES) {
  test(`the run graph and a step's log render in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    await page.goto("/projects/demo/runs");
    await page
      .getByRole("row")
      .filter({ hasText: "demo/seed-live" })
      .getByText("Implement")
      .click();

    const graph = page.getByRole("region", { name: "Run graph" });
    await expect(graph.locator(".react-flow__node").first()).toBeVisible();
    // the canvas follows the theme, never React Flow's own scheme
    expect(await background(page, ".react-flow")).toBe(RAISED[theme]);

    await page.getByRole("table", { name: "Steps" }).getByRole("row").nth(1).click();
    const output = page.getByRole("complementary", { name: "Step Implement" }).getByRole("region", {
      name: "Output",
    });
    // the transcript's notice rows (`NoticeRow`): a compaction, a retry, a refused limit, a line not understood yet
    await expect(output.getByText("Context compacted · 182K → 41K tokens")).toBeVisible();
    await expect(output.getByText("Not understood yet: system/vcs_state_changed")).toBeVisible();
    const fill = (text: string) =>
      output
        .locator("[data-notice-type]")
        .filter({ hasText: text })
        .evaluate((element) => getComputedStyle(element).backgroundColor);
    expect(await fill("Context compacted")).toBe(SUNKEN[theme]);
    expect(await fill("Usage limit reached")).not.toBe(SUNKEN[theme]);
    // errors in plain sight: the stepper (the refused limit and the failed test run), the folded line's count, the
    // rows' gutter; the stepper opens the failed call, highlighted
    const stepper = output.getByRole("group", { name: "Errors" });
    await expect(stepper).toHaveText(/2 errors/);
    const transcript = output.getByRole("list", { name: "Transcript" });
    await expect(transcript.getByText("1 failed")).toBeVisible();
    await expect(transcript.getByRole("listitem").first()).toHaveText(/^1/);
    await stepper.getByRole("button", { name: "Previous error" }).click();
    await expect(transcript.locator('details[data-highlight="error"]')).toBeVisible();
    // an edit call opens on its diff, an added line on its tint in either theme. The jump to the error stopped
    // following: back to the latest row first, which the `↓ Latest` button over the list's bottom covers until then
    await output.getByRole("button", { name: "Latest" }).click();
    await expect(output.getByRole("button", { name: "Latest" })).toBeHidden();
    await transcript.getByRole("button", { name: "Worked · edited 1 file" }).click();
    await transcript.locator("summary").filter({ hasText: "Edit src/widget.py" }).click();
    const diff = transcript.getByRole("group", { name: "Diff of src/widget.py" });
    await expect(diff.getByText("+    value = 1")).toBeVisible();
    expect(
      await diff
        .getByText("+    value = 1")
        .evaluate((element) => getComputedStyle(element).backgroundColor),
    ).not.toBe(SUNKEN[theme]);
    await diff.scrollIntoViewIfNeeded();
    await screenshot("step-edit", theme, await page.screenshot());
    await output.getByRole("searchbox", { name: "Search the transcript" }).fill("widget");
    await expect(output.getByText(/^1 of \d+$/)).toBeVisible();
    await screenshot("step-notices", theme, await page.screenshot());
    await output.getByRole("tab", { name: "log" }).click();
    await expect(output).toContainText("session started");
    await screenshot("run", theme, await page.screenshot());
    // the instructions its session received, a stack trace wider than the panel scrolling sideways
    await output.getByRole("tab", { name: "Instructions" }).click();
    const received = output.getByRole("list", { name: "Instructions received" });
    await expect(received.getByRole("listitem")).toHaveCount(2);
    await expect(received).toContainText("widget_renderer.py");
    await screenshot("step-instructions", theme, await page.screenshot());
    expect(errors).toEqual([]);
  });

  test(`a step's filed tasks render in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    // `task:seed-passed` left follow-ups: its `follow_ups` step created three tasks (`scripts/seeded_filed.py`)
    await page.goto("/projects/demo/runs");
    await page
      .getByRole("row")
      .filter({ hasText: "task:seed-passed" })
      .getByText("Succeeded")
      .click();
    await page.getByRole("table", { name: "Steps" }).getByRole("row").nth(1).click();
    const panel = page.getByRole("complementary", { name: "Step follow_ups" });
    await panel.getByRole("tab", { name: "Tasks" }).click();
    const created = panel.getByRole("group", { name: "Created" });
    await expect(created.getByRole("link", { name: "Pick a form library" })).toBeVisible();
    await expect(
      created.getByRole("link", { name: "gh:example/demo#42", exact: true }),
    ).toBeVisible();
    await screenshot("step-tasks", theme, await page.screenshot());
    expect(errors).toEqual([]);
  });

  test(`the Insights charts render in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    await page.goto("/projects/demo/insights");
    await expect(page.locator("main svg").first()).toBeVisible();
    // a bar's segment is a link: focused, it shows its ring and its day's tooltip says what a click opens
    const chart = page.getByRole("region", { name: "Runs per day" });
    await chart
      .getByRole("link", { name: /: \d+ runs$/ })
      .first()
      .focus();
    await expect(chart.getByRole("tooltip")).toContainText("Click: open these runs");
    // the seed's finished runs, whose medians the charts draw, are 8 to 20 days old
    await page.goto("/projects/demo/insights?range=30d&workflow=standard");
    await expect(page.locator("main svg").first()).toBeVisible();
    await expect(page.getByRole("img", { name: /^What a run costs:/ })).toBeVisible();
    await screenshot("insights", theme, await page.screenshot({ fullPage: true }));
    // the stage table: a day of a sparkline says its day, median and runs on focus
    const row = page
      .getByRole("table", { name: "Stages" })
      .getByRole("row", { name: /^Implement/ });
    const sparkline = row.getByRole("img", { name: /^Time per run, day by day/ });
    // in view before the focus: a scroll closes an open tooltip, the focus's own included
    await sparkline.scrollIntoViewIfNeeded();
    await expect(sparkline).toBeInViewport();
    await sparkline.focus();
    await expect(page.getByRole("tooltip")).toContainText("Median");
    await screenshot(
      "insights-stages",
      theme,
      await page.getByRole("table", { name: "Stages" }).screenshot(),
    );
    // the stage panel's time and cost charts and its totals
    await row.click();
    const panel = page.getByRole("complementary", { name: "Stage Implement" });
    await expect(panel.getByRole("img", { name: /^Cost per run, day by day:/ })).toBeVisible();
    await expect(panel.getByText("Share of the workflow")).toBeVisible();
    await screenshot("insights-stage", theme, await page.screenshot());
    expect(errors).toEqual([]);
  });
}
