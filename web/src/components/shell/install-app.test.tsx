import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { HttpResponse } from "msw";

import { UserMenu } from "@/components/shell/user-menu";
import * as demo from "@/lib/demo";
import { followInstallOffer } from "@/lib/install-app";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

let unfollow: () => void;

beforeEach(() => {
  server.use(
    http.untyped.get("/api/v1/account/push-key", () => new HttpResponse(null, { status: 404 })),
  );
  unfollow = followInstallOffer();
});

afterEach(() => {
  unfollow();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  Reflect.deleteProperty(navigator, "standalone");
});

/** The browser offers to install fact; returns its install prompt. */
function offerInstall() {
  const prompt = vi.fn(() => Promise.resolve());
  const event = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), { prompt });
  act(() => {
    window.dispatchEvent(event);
  });
  expect(event.defaultPrevented).toBe(false); // the browser's own offer stays
  return prompt;
}

async function openMenu() {
  fireEvent.click(await screen.findByRole("button", { name: /^Account menu/ }));
  expect(screen.getByRole("menu", { name: "Account" })).toBeInTheDocument();
}

const row = () => screen.queryByRole("menuitem", { name: "Install fact" });

function onIphone() {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0)",
  );
}

test("an offer made before the menu opens is prompted once, and a new offer brings the row back", async () => {
  const prompt = offerInstall();
  renderWithRouter(<UserMenu />);
  await openMenu();
  fireEvent.click(screen.getByRole("menuitem", { name: "Install fact" }));
  expect(prompt).toHaveBeenCalledOnce();

  await openMenu();
  expect(row()).toBeNull();
  offerInstall();
  expect(row()).toBeInTheDocument();
});

test("the row goes once fact is installed", async () => {
  offerInstall();
  renderWithRouter(<UserMenu />);
  await openMenu();
  expect(row()).toBeInTheDocument();
  act(() => {
    window.dispatchEvent(new Event("appinstalled"));
  });
  expect(row()).toBeNull();
});

test("an iPhone says how to add fact to the Home Screen", async () => {
  onIphone();
  renderWithRouter(<UserMenu />);
  await openMenu();
  expect(row()).toHaveAttribute("aria-disabled", "true");
  expect(row()).toHaveAccessibleDescription(/Add to Home Screen/);
});

test.each([
  ["where the browser offers no install", () => undefined],
  [
    "in the installed app",
    () => {
      offerInstall();
      vi.stubGlobal("matchMedia", (query: string) => ({
        matches: query === "(display-mode: standalone)",
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }));
    },
  ],
  [
    "in the installed app on an iPhone",
    () => {
      onIphone();
      Object.defineProperty(navigator, "standalone", { configurable: true, value: true });
    },
  ],
  [
    "in the demo",
    () => {
      offerInstall();
      vi.spyOn(demo, "currentDemo").mockReturnValue({ project: "fact", now: new Date(0) });
    },
  ],
])("the row is absent %s", async (_, arrange) => {
  arrange();
  renderWithRouter(<UserMenu />);
  await openMenu();
  expect(row()).toBeNull();
});
