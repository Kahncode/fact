import { fireEvent, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { UserMenu } from "@/components/shell/user-menu";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("the avatar opens who is signed in and the menu; Sign out ends the session", async () => {
  const assign = vi.fn();
  const { href, origin } = window.location;
  vi.stubGlobal("location", { href, origin, assign });
  let loggedOut = false;
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({ auth_class: "user", name: "Ada Lovelace", provider: "github" }),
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
  await vi.waitFor(() => {
    expect(assign).toHaveBeenCalledWith("/login");
  });
  expect(loggedOut).toBe(true);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  vi.unstubAllGlobals();
});

test("the theme choice sets the page's theme at once, is saved, and System forgets it", async () => {
  renderWithRouter(<UserMenu />);
  fireEvent.click(await screen.findByRole("button", { name: /^Account menu/ }));
  expect(screen.getByRole("menuitemradio", { name: "System" })).toHaveAttribute(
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
  expect(localStorage.getItem("fact-theme")).toBeNull();
  // jsdom has no system dark setting: System is light here
  expect(document.documentElement).toHaveAttribute("data-theme", "light");
});
