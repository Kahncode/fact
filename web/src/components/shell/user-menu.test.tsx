import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse } from "msw";
import { beforeEach, expect, test, vi } from "vitest";

import { UserMenu } from "@/components/shell/user-menu";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// a factory that notifies no device: the switch has its own tests (notify-device.test.tsx)
beforeEach(() => {
  server.use(
    http.untyped.get("/api/v1/account/push-key", () => new HttpResponse(null, { status: 404 })),
  );
});

test("the avatar opens who is signed in and the menu; Sign out ends the session", async () => {
  const assign = vi.fn();
  const { href, origin } = window.location;
  vi.stubGlobal("location", { href, origin, assign });
  let loggedOut = false;
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        author: "ada",
        name: "Ada Lovelace",
        provider: "github",
        factory_admin: false,
        can_invite: false,
      }),
    ),
    http.post("/api/v1/auth/logout", ({ response }) => {
      loggedOut = true;
      return response(204).empty();
    }),
  );
  renderWithRouter(<UserMenu />);

  fireEvent.click(await screen.findByRole("button", { name: "Account menu, Ada Lovelace" }));

  const menu = screen.getByRole("menu", { name: "Account" });
  expect(menu).toHaveTextContent("Ada Lovelace");
  expect(menu).toHaveTextContent("Signed in with GitHub");
  expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
  await waitFor(() => {
    expect(assign).toHaveBeenCalledWith("/login");
  });
  expect(loggedOut).toBe(true);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  vi.unstubAllGlobals();
});

test("the theme choice sets the page's theme at once, is Light until then, and is saved", async () => {
  renderWithRouter(<UserMenu />);
  fireEvent.click(await screen.findByRole("button", { name: /^Account menu/ }));
  expect(screen.getByRole("menuitemradio", { name: "Light" })).toHaveAttribute(
    "aria-checked",
    "true",
  );

  fireEvent.click(screen.getByRole("menuitemradio", { name: "Dark" }));
  expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  expect(localStorage.getItem("fact-theme")).toBe("dark");
  expect(screen.getByRole("menuitemradio", { name: "Dark" })).toHaveAttribute(
    "aria-checked",
    "true",
  );

  fireEvent.click(screen.getByRole("menuitemradio", { name: "System" }));
  expect(localStorage.getItem("fact-theme")).toBe("system");
  // jsdom has no system dark setting: System is light here
  expect(document.documentElement).toHaveAttribute("data-theme", "light");
});

function signedIn(factoryAdmin: boolean) {
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        author: "ada",
        name: "Ada",
        factory_admin: factoryAdmin,
        can_invite: false,
      }),
    ),
  );
}

test.each([
  ["a factory admin sees API tokens, then Admin, which opens /admin", true],
  ["anyone else sees API tokens and no Admin", false],
])("%s", async (_, factoryAdmin) => {
  signedIn(factoryAdmin);
  const { router } = renderWithRouter(<UserMenu />);
  fireEvent.click(await screen.findByRole("button", { name: "Account menu, Ada" }));
  const admin = screen.queryByRole("menuitem", { name: "Admin" });
  // in their own group, right under who is signed in
  expect(screen.getAllByRole("menuitem")[0]).toHaveAccessibleName("API tokens");
  if (!factoryAdmin) {
    expect(admin).toBeNull();
    return;
  }
  expect(screen.getAllByRole("menuitem")[1]).toBe(admin);
  fireEvent.click(screen.getByRole("menuitem", { name: "Admin" }));
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/admin");
  });
});

test("API tokens opens the person's own tokens page", async () => {
  signedIn(false);
  const { router } = renderWithRouter(<UserMenu />);
  fireEvent.click(await screen.findByRole("button", { name: "Account menu, Ada" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "API tokens" }));
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/account/api-tokens");
  });
});

test("a visitor not signed in sees no API tokens", async () => {
  server.use(
    http.untyped.get("/api/v1/auth/session", () => new HttpResponse(null, { status: 401 })),
  );
  renderWithRouter(<UserMenu />);
  fireEvent.click(await screen.findByRole("button", { name: "Account menu, Not signed in" }));
  expect(screen.queryByRole("menuitem", { name: "API tokens" })).toBeNull();
});
