import { expect, test } from "./fixtures";
import {
  background,
  INK,
  PAPER,
  RAISED,
  SAGE,
  screenshot,
  SCREENS,
  SUNKEN,
  THEMES,
  withSystemTheme,
} from "./theme-helpers";

// The light and dark themes (docs/web/design/DESIGN.md, Dark theme) against the seeded API: the theme is on <html>
// before first paint (the saved choice, else light), the user menu's choice persists, and the key pages render
// in both themes: every page the scenarios visit, the login page, AI edit's page, Admin's Kill switch halted and not
// (with the halted banner), an inbox item, the run graph, a step's log, a step's
// filed tasks and the Insights charts included. With FACT_SCREENS set (`pnpm e2e:screens`), each screenshot is also
// written to `e2e/.screens/<name>-<theme>.png`, and each key page is screenshotted, for a person or an agent to open and
// compare before and after a UI change. The run and Insights pages are `themes-runs.spec.ts`'s.

test("the app is light on a dark system until System is chosen, whose theme is on <html> before the body exists", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/projects/demo");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: /^Account menu/ }).click();
  await page.getByRole("menuitemradio", { name: "System" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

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

  // System follows the system's (light) setting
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
      ["/projects/demo/chats/gh%3Aexample%2Fdemo%231", "demo-task-plan"],
      ["/chats", "home-chats"],
      ["/projects/demo/chats", "demo-chats"],
      ["/projects/demo/improve/benchmarks", "demo-benchmarks"],
      ["/projects/demo/improve/benchmarks/fact%3Ademo%2Fbench-1", "demo-benchmark-task"],
      ["/projects/demo/improve/experiments", "demo-experiments"],
      ["/projects/demo/improve/experiments/verify_tool", "demo-experiment"],
      ["/projects/demo/improve/scorers", "demo-scorers"],
      // `empty` has nothing in it: each tab shows its empty state
      ["/projects/empty/tasks", "empty-tasks"],
      ["/projects/empty/runs", "empty-runs"],
      ["/projects/empty/inbox", "empty-inbox"],
      ["/projects/empty/insights", "empty-insights"],
      ["/projects/empty/improve/benchmarks", "empty-benchmarks"],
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

  test(`Admin's Kill switch and the halted banner render in the ${theme} theme`, async ({
    page,
    playwright,
    seededApi,
  }) => {
    const errors = await withSystemTheme(page, theme);
    await page.goto("/admin/kill-switch");
    await expect(page.getByText(/starts work as usual/)).toBeVisible();
    await screenshot("admin-kill-switch", theme, await page.screenshot({ fullPage: true }));
    // halted with the service token, as `docs/deploy.md`'s curl does: the page and every page's banner say so
    const request = await playwright.request.newContext({ extraHTTPHeaders: seededApi.service });
    const halted = await request.put("/api/v1/admin/halt", { data: { reason: "a bad release" } });
    expect(halted.ok()).toBe(true);
    await page.reload();
    await expect(page.getByRole("button", { name: "Release" }).first()).toBeVisible();
    expect(await background(page, "body")).toBe(PAPER[theme]);
    await screenshot("admin-kill-switch-halted", theme, await page.screenshot({ fullPage: true }));
    await page.goto("/projects/demo");
    await expect(page.getByText("The factory is halted")).toBeVisible();
    await screenshot("demo-halted", theme, await page.screenshot({ fullPage: true }));
    expect(errors).toEqual([]);
  });

  test(`New project's options render in the ${theme} theme`, async ({ page }) => {
    const errors = await withSystemTheme(page, theme);
    // a home without `.fact/project.yaml` asks Tasks and where they run as radio cards
    await page.goto("/new/project");
    await page.getByRole("radio", { name: "example/no-config" }).check();
    const tasks = page.getByRole("radiogroup", { name: "Tasks", exact: true });
    await expect(tasks).toBeVisible();
    // a choice is a card on `paper-raised`
    expect(
      await tasks
        .getByRole("radio", { name: /fact's own tasks/ })
        .locator("xpath=ancestor::label[1]")
        .evaluate((element) => getComputedStyle(element).backgroundColor),
    ).toBe(RAISED[theme]);
    await screenshot("new-project-options", theme, await page.screenshot({ fullPage: true }));
    expect(errors).toEqual([]);
  });

  test(`a live log's latest button renders in the ${theme} theme`, async ({
    page,
    playwright,
    seededApi,
  }) => {
    const errors = await withSystemTheme(page, theme);
    // `task:seed-live`'s log (`scripts/seeded_live.py`) gets lines as the worker appends them
    const request = await playwright.request.newContext({ extraHTTPHeaders: seededApi.service });
    await page.goto("/projects/demo/runs");
    await page
      .getByRole("row")
      .filter({ hasText: "task:seed-live" })
      .getByText("Implement")
      .click();
    await page.getByRole("table", { name: "Steps" }).getByRole("row").nth(1).click();
    const output = page.getByRole("complementary", { name: "Step Implement" }).getByRole("region", {
      name: "Output",
    });
    await output.getByRole("tab", { name: "log" }).click();
    const runId = new URL(page.url()).pathname.split("/").at(-1) ?? "";
    const append = async (text: string) => {
      const url = `/api/v1/artifacts/runs/${runId}/implement/1/output.log`;
      const size = Number((await request.head(url)).headers()["content-length"]);
      expect((await request.patch(`${url}?offset=${String(size)}`, { data: text })).ok()).toBe(
        true,
      );
    };
    const lines = (from: number, to: number) =>
      Array.from({ length: to - from + 1 }, (_, i) => `line ${String(from + i)}\n`).join("");
    await append(lines(1, 200));
    const log = output.getByRole("list", { name: "Log lines" });
    // at the bottom it follows; scrolled up it stops and counts what arrives
    await expect(log.getByText("line 200", { exact: true })).toBeVisible();
    // the list may still be settling at the bottom (and scroll back there): scroll up until it stops following,
    // which its `Latest` button shows, before more lines arrive
    await expect(async () => {
      await log.evaluate((element) => {
        element.scrollTop = 0;
      });
      await expect(output.getByRole("button", { name: "Latest" })).toBeVisible({ timeout: 1000 });
    }).toPass();
    await append(lines(201, 203));
    const latest = output.getByRole("button", { name: "3 new" });
    await expect(latest).toBeVisible();
    expect(await latest.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe(
      SAGE[theme],
    );
    await screenshot("log-latest", theme, await page.screenshot());
    await latest.click();
    await expect(log.getByText("line 203", { exact: true })).toBeVisible();
    await expect(latest).toBeHidden();
    await request.dispose();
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
