import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { type Page } from "@playwright/test";

import { expect, test } from "./fixtures";

// The light and dark themes (docs/web/design/DESIGN.md, Dark theme) against the seeded API: the theme is on <html>
// before first paint (the saved choice, else the system's), the user menu's choice persists, and the key pages render
// in both themes: every page the scenarios visit, the login page, AI edit's page, an inbox item, the run graph, a step's log, a step's
// filed tasks and the Insights charts included. With FACT_SCREENS set (`pnpm e2e:screens`), each screenshot is also
// written to `e2e/.screens/<name>-<theme>.png`, and each key page is screenshotted, for a person or an agent to open and
// compare before and after a UI change.

const THEMES = ["light", "dark"] as const;
type Theme = (typeof THEMES)[number];

// tokens.json: the page (`paper`), a card (`paper-raised`) and a field (`paper-sunken`), as the browser computes them
const PAPER: Record<Theme, string> = { light: "rgb(240, 236, 225)", dark: "rgb(29, 28, 25)" };
const RAISED: Record<Theme, string> = { light: "rgb(248, 246, 239)", dark: "rgb(39, 38, 34)" };
const SUNKEN: Record<Theme, string> = { light: "rgb(230, 225, 211)", dark: "rgb(22, 21, 18)" };
// what fills a pencil image's masks: the pencil (`ink`) and the accent (`sage`)
const INK: Record<Theme, string> = { light: "rgb(47, 46, 43)", dark: "rgb(236, 231, 218)" };
const SAGE: Record<Theme, string> = { light: "rgb(90, 117, 96)", dark: "rgb(134, 162, 139)" };

const SCREENS = Boolean(process.env.FACT_SCREENS);

/** Attaches `body` to the report as `<name>-<theme>.png` and, with FACT_SCREENS set, writes it under `e2e/.screens/`. */
async function screenshot(name: string, theme: Theme, body: Buffer): Promise<void> {
  const file = `${name}-${theme}.png`;
  await test.info().attach(file, { body, contentType: "image/png" });
  if (SCREENS) {
    const folder = path.join(test.info().project.testDir, ".screens");
    mkdirSync(folder, { recursive: true });
    writeFileSync(path.join(folder, file), body);
  }
}

/** Starts the page with `theme` as the system's setting and no saved choice; returns the errors the page throws. */
async function withSystemTheme(page: Page, theme: Theme): Promise<Error[]> {
  await page.emulateMedia({ colorScheme: theme });
  const errors: Error[] = [];
  page.on("pageerror", (error) => {
    errors.push(error);
  });
  return errors;
}

async function background(page: Page, selector: string): Promise<string> {
  return page
    .locator(selector)
    .first()
    .evaluate((element) => getComputedStyle(element).backgroundColor);
}

test("with no saved choice, the system's dark setting is on <html> before the body exists", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  // runs before the page's own scripts: records the theme the moment <body> is created, before anything is painted
  await page.addInitScript(() => {
    const seen = new MutationObserver(() => {
      if ((document.body as HTMLElement | null) !== null) {
        document.documentElement.dataset.themeAtBody =
          document.documentElement.getAttribute("data-theme") ?? "none";
        seen.disconnect();
      }
    });
    seen.observe(document, { childList: true, subtree: true });
  });
  await page.goto("/projects/demo");
  await expect(page.locator("html")).toHaveAttribute("data-theme-at-body", "dark");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(await background(page, "body")).toBe(PAPER.dark);
});

test("choosing Dark in the user menu turns the app dark and persists across reloads", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/projects/demo");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

  await page.getByRole("button", { name: /^Account menu/ }).click();
  await page.getByRole("menuitemradio", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  expect(await background(page, "body")).toBe(PAPER.dark);

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  // System goes back to the system's (light) setting and forgets the choice
  await page.getByRole("button", { name: /^Account menu/ }).click();
  await page.getByRole("menuitemradio", { name: "System" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});

for (const theme of THEMES) {
  test(`the key pages render in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    // each page and the name of its screenshot
    const pages: [string, string][] = [
      ["/", "home"],
      ["/projects", "projects"],
      ["/projects/demo", "demo"],
      ["/projects/demo/inbox", "demo-inbox"],
      ["/projects/demo/tasks", "demo-tasks"],
      ["/projects/demo/runs", "demo-runs"],
      ["/projects/demo/settings", "demo-settings"],
      ["/new/project", "new-project"],
      ["/projects/widgets/onboarding", "widgets-onboarding"],
      ["/projects/demo/tasks/gh%3Aexample%2Fdemo%231", "demo-task"],
      ["/projects/demo/tasks/gh%3Aexample%2Fdemo%231/plan", "demo-task-plan"],
      // `empty` has nothing in it: each tab shows its empty state
      ["/projects/empty/tasks", "empty-tasks"],
      ["/projects/empty/runs", "empty-runs"],
      ["/projects/empty/inbox", "empty-inbox"],
      ["/projects/empty/insights", "empty-insights"],
    ];
    // one test loads every page in turn: the budget grows with the pages, as a test per page would get
    test.setTimeout(pages.length * 10_000);
    for (const [url, name] of pages) {
      await page.goto(url);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
      expect(await background(page, "body")).toBe(PAPER[theme]);
      // only for `pnpm e2e:screens`: `pnpm e2e` asserts and moves on
      if (SCREENS) {
        // the heading shows before the data: every "Loading the …" state goes before the shot, or the page is broken
        await expect(page.getByText(/^Loading\b/)).toHaveCount(0);
        await screenshot(name, theme, await page.screenshot({ fullPage: true }));
      }
    }
    expect(errors).toEqual([]);
  });

  test(`the header's logomark is its masks in ink and sage in the ${theme} theme`, async ({
    page,
  }) => {
    const errors = await withSystemTheme(page, theme);
    await page.goto("/projects/demo");
    const home = page.getByRole("link", { name: "fact home" });
    const layer = (name: string) => home.locator(`[data-pencil-layer="${name}"]`);
    const fill = (name: string) =>
      layer(name).evaluate((element) => {
        const style = getComputedStyle(element);
        return { color: style.backgroundColor, mask: style.maskImage };
      });
    for (const [name, color] of [
      ["line", INK[theme]],
      ["accent", SAGE[theme]],
    ] as const) {
      const { color: filled, mask } = await fill(name);
      expect(filled).toBe(color);
      expect(mask).toContain(`/brand/pencil/logomark-${name}.webp`);
    }
    // no tile behind it: its cell is transparent, on the header's paper
    expect(
      await home.locator("..").evaluate((cell) => getComputedStyle(cell).backgroundColor),
    ).toBe("rgba(0, 0, 0, 0)");
    await screenshot("logomark", theme, await home.screenshot());
    expect(errors).toEqual([]);
  });

  test(`the AI edit page renders in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    // Settings' AI edit starts `demo`'s edit (`scripts/seeded_edit.py`): the agent speaks first
    await page.goto("/projects/demo/settings");
    await page.getByRole("button", { name: "AI edit" }).click();
    await expect(page).toHaveURL(/\/projects\/demo\/edit$/);
    await expect(page.getByText(/What would you like to change/)).toBeVisible();
    expect(await background(page, "body")).toBe(PAPER[theme]);
    await screenshot("demo-edit", theme, await page.screenshot({ fullPage: true }));
    expect(errors).toEqual([]);
  });

  test(`New project's options render in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    // a home without `.fact/project.yaml` asks Tasks, Merging and Agent as radio cards
    await page.goto("/new/project");
    await page.getByRole("radio", { name: "example/no-config" }).check();
    const agent = page.getByRole("radiogroup", { name: "Agent" });
    await expect(agent).toBeVisible();
    // a choice is a card on `paper-raised`
    expect(
      await agent
        .getByRole("radio", { name: /Codex/ })
        .locator("xpath=ancestor::label[1]")
        .evaluate((element) => getComputedStyle(element).backgroundColor),
    ).toBe(RAISED[theme]);
    await screenshot("new-project-options", theme, await page.screenshot({ fullPage: true }));
    expect(errors).toEqual([]);
  });

  test(`an inbox item renders in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    // the inbox opens its first item in the pane beside the list (which item depends on what the scenarios resolved)
    await page.goto("/projects/demo/inbox");
    const pane = page.getByRole("complementary", { name: "Inbox item" });
    await expect(pane.getByRole("heading", { level: 2 }).first()).toBeVisible();
    await expect(pane.getByText(/^Loading\b/)).toHaveCount(0); // its Task section included
    await screenshot("inbox-item", theme, await page.screenshot());
    expect(errors).toEqual([]);
  });

  test.describe("signed out", () => {
    test.use({ storageState: { cookies: [], origins: [] } });

    test(`the login page renders in the ${theme} theme`, async ({ page }) => {
      const errors = await withSystemTheme(page, theme);
      await page.goto("/login");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in");
      expect(await background(page, "body")).toBe(PAPER[theme]);
      if (SCREENS) await screenshot("login", theme, await page.screenshot());
      expect(errors).toEqual([]);
    });
  });

  test(`the run graph and a step's log render in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    await page.goto("/projects/demo/runs");
    await page
      .getByRole("row")
      .filter({ hasText: "task:seed-live" })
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
    await page.goto("/projects/demo/insights?workflow=standard");
    await expect(page.locator("main svg").first()).toBeVisible();
    await expect(page.getByRole("img", { name: /^What a run costs:/ })).toBeVisible();
    await screenshot("insights", theme, await page.screenshot({ fullPage: true }));
    // the stage table: a day of a sparkline says its day, median and runs on focus
    const row = page
      .getByRole("table", { name: "Stages" })
      .getByRole("row", { name: /^Implement/ });
    await row.getByRole("img", { name: /^Time per run, day by day/ }).focus();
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

  test(`a field on a card is an inset well in the ${theme} theme`, async ({ page }) => {
    await withSystemTheme(page, theme);
    await page.goto("/projects/demo/tasks");
    await page.getByRole("button", { name: /^demo/ }).click();
    const field = page.getByRole("textbox", { name: "Find a project" });
    await expect(field).toBeVisible();
    // the switcher floats on the card colour; its field is the sunken paper, not the card with a 1 px border
    const surface = await field.evaluate((element) => {
      let at: Element | null = element.parentElement;
      while (at && getComputedStyle(at).backgroundColor === "rgba(0, 0, 0, 0)")
        at = at.parentElement;
      return at ? getComputedStyle(at).backgroundColor : "";
    });
    expect(surface).toBe(RAISED[theme]);
    // focused, a field lifts to the card colour; at rest it is the inset well
    await field.blur();
    await expect
      .poll(() => field.evaluate((element) => getComputedStyle(element).backgroundColor))
      .toBe(SUNKEN[theme]);
    await screenshot("field-on-card", theme, await page.screenshot());
  });
}
