import { type Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { PAGES } from "./pages";
import { PHONE } from "./phone";
import { runOf } from "./run-steps";
import { screenshot, SCREENS, THEMES, withSystemTheme, type Theme } from "./theme-helpers";
import { WEB_URL } from "./web";

// Every page holds at a phone's and a small tablet's width (docs/design/patterns.md, The narrow layout), signed in and,
// for the public ones, signed out: the page never scrolls sideways as a whole, and every control can be brought into
// view, past neither the window's edge nor the bottom bar. A layout does not depend on the theme, so one is checked;
// with FACT_SCREENS set (`pnpm e2e:screens`) both are, and each page's 390 px screenshot is written as
// `<page>-390-<theme>.png`. The scenarios run beside each other, as each page takes a second.

test.describe.configure({ mode: "parallel" });
test.use(PHONE);

const WIDTHS = [390, 768] as const;
const CHECKED: readonly Theme[] = SCREENS ? THEMES : ["light"];

/** What does not fit the window: how far the page scrolls sideways, and the controls nobody can reach. */
function misfits(): string[] {
  const root = document.documentElement;
  const found: string[] = [];
  const name = (element: Element) =>
    `${element.tagName.toLowerCase()} "${(element.getAttribute("aria-label") ?? element.textContent).trim().slice(0, 60)}"`;
  if (root.scrollWidth > root.clientWidth)
    found.push(`the page is ${String(root.scrollWidth)} px wide`);
  // an open dialog is drawn outside `main`, over the page, and holds as the page does
  for (const dialog of document.querySelectorAll("[role='dialog']"))
    if (dialog.scrollWidth > dialog.clientWidth) found.push(`${name(dialog)} scrolls sideways`);

  /** Whether a box around the control scrolls it sideways, as a table's does, or pans it, as the run graph's. */
  const scrolledSideways = (control: Element) => {
    for (let box = control.parentElement; box && box !== document.body; box = box.parentElement) {
      if (box.matches(".react-flow")) return true;
      const { overflowX } = getComputedStyle(box);
      if (["auto", "scroll"].includes(overflowX) && box.scrollWidth > box.clientWidth) return true;
    }
    return false;
  };
  // at the end of every scroll, what the bottom bar still covers stays under it
  for (const element of [
    root,
    ...document.querySelectorAll(":is(main, [role='dialog']), :is(main, [role='dialog']) *"),
  ])
    if (element.scrollHeight > element.clientHeight) element.scrollTop = element.scrollHeight;
  const bar = document.querySelector("nav.sticky.bottom-0");
  const controls =
    ":is(main, [role='dialog']) :is(a[href], button, input, select, textarea, summary, [tabindex='0'])";
  for (const control of document.querySelectorAll(controls)) {
    const box = control.getBoundingClientRect();
    if (!control.checkVisibility({ visibilityProperty: true }) || box.width <= 1) continue;
    const outside = box.left < -1 || box.right > root.clientWidth + 1;
    if (outside && !scrolledSideways(control)) found.push(`${name(control)} is past the edge`);
    const over = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
    if (over && bar?.contains(over)) found.push(`${name(control)} is behind the bottom bar`);
  }
  return found;
}

// a full-page screenshot has the bottom bar at the page's end, not across its middle, and no desktop scrollbar
const AS_ON_A_PHONE = `
  ::-webkit-scrollbar { display: none; }
  nav.sticky.bottom-0 { position: static; }
`;

/** The open page fits each width, once what it loads is there; its screenshot is of the phone's. */
async function expectFits(page: Page, name: string, theme: Theme) {
  // Settings reads each repository's setup from GitHub: a page gets the budget its scenario counts for it
  await expect(page.getByText(/^Loading\b/)).toHaveCount(0, { timeout: 10_000 });
  if (SCREENS) {
    const body = await page.screenshot({ fullPage: true, style: AS_ON_A_PHONE });
    await screenshot(`${name}-390`, theme, body);
  }
  for (const width of WIDTHS) {
    await page.setViewportSize({ ...PHONE.viewport, width });
    expect.soft(await page.evaluate(misfits), `${name} at ${String(width)} px`).toEqual([]);
  }
  await page.setViewportSize(PHONE.viewport);
}

async function open(page: Page, url: string) {
  await page.goto(url);
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
}

const GROUP = 8;
/** `PAGES` and those only this check opens, `GROUP` to a scenario. */
const VISITED = [
  ...PAGES,
  ["/projects/demo/insights", "demo-insights"],
  ["/projects/demo/insights?workflow=standard", "demo-insights-workflow"],
  ["/projects/demo/insights?workflow=standard&stage=implement", "demo-insights-stage"],
  ["/projects/demo/chats/new", "demo-new-chat"],
  ["/projects/empty/onboarding", "empty-onboarding"],
  ["/account/api-tokens", "api-tokens"],
  ["/admin/danger-zone", "admin-danger-zone"],
  ["/nowhere", "not-found"],
] as const;
const GROUPS = Array.from({ length: Math.ceil(VISITED.length / GROUP) }, (_, i) =>
  VISITED.slice(i * GROUP, (i + 1) * GROUP),
);

for (const theme of CHECKED) {
  for (const [index, pages] of GROUPS.entries()) {
    test(`the pages hold at every narrow width, ${String(index + 1)} (${theme})`, async ({
      page,
    }) => {
      test.setTimeout(pages.length * 10_000);
      await withSystemTheme(page, theme);
      for (const [url, name] of pages) {
        await open(page, url);
        await expectFits(page, name, theme);
      }
    });
  }

  test(`a run, its graph and its open step hold (${theme})`, async ({ page }) => {
    await withSystemTheme(page, theme);
    await open(page, `/projects/demo/runs/${await runOf(page, "fact:demo/seed-live")}`);
    await expectFits(page, "run", theme);
    await page.getByRole("button", { name: "Graph", exact: true }).click();
    await expectFits(page, "run-graph", theme);
    await page.getByRole("button", { name: "Steps", exact: true }).click();
    await page.getByRole("list", { name: "Steps" }).getByRole("button").first().click();
    await expect(page.getByRole("main", { name: "Step Implement" })).toBeVisible();
    await expectFits(page, "run-step", theme);
  });

  test(`Settings' forms hold (${theme})`, async ({ page }) => {
    await withSystemTheme(page, theme);
    await open(page, "/projects/demo/settings");
    await page
      .getByRole("region", { name: "Pool local" })
      .getByRole("button", { name: "Connect a runner" })
      .click();
    await expect(page.getByLabel("The command", { exact: true })).toBeVisible();
    await expectFits(page, "demo-settings-forms", theme);
    // `empty` has no run open, so it can be deleted
    await open(page, "/projects/empty/settings");
    await page.getByRole("button", { name: "Delete project" }).click();
    await expect(page.getByRole("dialog", { name: "Delete empty" })).toBeVisible();
    await expectFits(page, "empty-settings-delete", theme);
  });

  test(`AI edit's chat holds (${theme})`, async ({ page }) => {
    await withSystemTheme(page, theme);
    const started = await page.request.post("/api/v1/projects/demo/planning-sessions", {
      data: { message: "What is out of date in `.fact/`?" },
      headers: { Origin: WEB_URL },
    });
    expect(started.ok(), await started.text()).toBe(true);
    const { key } = (await started.json()) as { key: string };
    await page.goto(`/projects/demo/chats/${encodeURIComponent(key)}`);
    await expect(page.getByText(/What would you like to change/)).toBeVisible();
    await expectFits(page, "demo-edit", theme);
  });

  test(`New project's options hold (${theme})`, async ({ page }) => {
    await withSystemTheme(page, theme);
    await open(page, "/new/project");
    await page.getByRole("radio", { name: "example/no-config" }).check();
    await expect(page.getByRole("radiogroup", { name: "Tasks", exact: true })).toBeVisible();
    await expectFits(page, "new-project-options", theme);
  });

  test(`Admin's forms and the halted banner hold (${theme})`, async ({ page }) => {
    await withSystemTheme(page, theme);
    await open(page, "/admin/danger-zone");
    await page.getByRole("button", { name: "Stop all open runs" }).click();
    await page.getByRole("button", { name: "Halt factory" }).click();
    await expectFits(page, "admin-forms", theme);
    const halt = page.getByRole("form", { name: "Halt the factory" });
    await halt.getByRole("textbox").fill("A bad release.");
    await halt.getByRole("button", { name: "Halt" }).click();
    await expect(page.getByRole("button", { name: "Release" }).first()).toBeVisible();
    await expectFits(page, "admin-halted", theme);
    await open(page, "/projects/demo");
    await expect(page.getByText("The factory is halted")).toBeVisible();
    await expectFits(page, "demo-halted", theme);
  });

  test.describe("signed out", () => {
    test.use({ storageState: { cookies: [], origins: [] } });

    test(`the login pages and a public project hold (${theme})`, async ({ page }) => {
      await withSystemTheme(page, theme);
      const pages = [
        ["/login", "login"],
        ["/admin/login", "admin-login"],
        ["/projects/demo", "public-demo"],
        ["/projects/demo/inbox", "public-inbox"],
        ["/projects/demo/tasks", "public-tasks"],
        ["/projects/demo/tasks/gh%3Aexample%2Fdemo%231", "public-task"],
        ["/projects/demo/chats", "public-chats"],
        ["/projects/demo/chats/gh%3Aexample%2Fdemo%231", "public-chat"],
        ["/projects/demo/runs", "public-runs"],
        ["/projects/demo/insights", "public-insights"],
        ["/projects/demo/improve/benchmarks", "public-benchmarks"],
        ["/projects/demo/improve/scorers/code_quality", "public-scorer"],
      ] as const;
      test.setTimeout(pages.length * 10_000);
      for (const [url, name] of pages) {
        await open(page, url);
        await expectFits(page, name, theme);
      }
    });
  });
}
