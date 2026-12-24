import { expect, type Locator, type Page } from "@playwright/test";

// The narrow layout's scenarios (docs/design/patterns.md, The narrow layout) run at a phone's width: `test.use(PHONE)`
// in a spec file puts every scenario of it in a 390 by 844 px window that takes taps. The other spec files stay at the
// desktop's 1280 px (`playwright.config.ts`).

export const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true };

/** The open sheet named `label` (the project switcher's Go to, More, Account, a sidebar's, More actions). */
export function sheet(page: Page, label: string) {
  return page.getByRole("dialog", { name: label });
}

/** Opens More in the bottom bar and waits for its sheet. */
export async function openMore(page: Page) {
  await page
    .getByRole("navigation", { name: "Project" })
    .getByRole("button", { name: "More" })
    .click();
  await expect(sheet(page, "More")).toBeVisible();
  return sheet(page, "More");
}

/** Opens the list's filters and waits for their sheet. */
export async function openFilters(page: Page) {
  await page.getByRole("button", { name: /^Filters/ }).click();
  await expect(sheet(page, "Filters")).toBeVisible();
  return sheet(page, "Filters");
}

/** Neither the page nor `list` is wider than its place, so nothing scrolls sideways. */
export async function expectNoSidewaysScroll(page: Page, list: Locator) {
  await expect(list).toBeVisible();
  const over = (element: Element) => element.scrollWidth - element.clientWidth;
  expect(await page.locator("html").evaluate(over)).toBeLessThanOrEqual(0);
  expect(await list.evaluate(over)).toBeLessThanOrEqual(0);
}

/** The open chat's Chat | Plan switch. */
export function chatSwitch(page: Page, view: string | RegExp) {
  return page
    .getByRole("region", { name: "Chat" })
    .getByRole("group", { name: "Show" })
    .getByRole("button", { name: view });
}

/** The page itself does not scroll: what is on it fits the window. */
export async function expectFillsWindow(page: Page) {
  await expect
    .poll(() =>
      page.evaluate(() => {
        const { scrollHeight, scrollWidth, clientHeight, clientWidth } = document.documentElement;
        return scrollHeight <= clientHeight && scrollWidth <= clientWidth;
      }),
    )
    .toBe(true);
}
