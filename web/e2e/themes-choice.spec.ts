import { expect, test } from "./fixtures";
import { background, PAPER } from "./theme-helpers";

// Choosing a theme (docs/design/foundations.md, Dark theme) against the seeded API: light until a person chooses, the
// choice on <html> before first paint, and kept across reloads.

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
