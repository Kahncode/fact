import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { HaltBanner } from "@/components/shell/halt-banner";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The banner every page shows while the factory is halted: since when, by whom and why; Release a factory admin's.

const HALT: Schemas["HaltOut"] = {
  halted_at: "2026-12-13T10:00:00Z",
  set_by: "ada",
  reason: "a bad release",
};

function serve(halt: Schemas["HaltOut"] | null, factoryAdmin: boolean) {
  const released: string[] = [];
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        author: "ada",
        factory_admin: factoryAdmin,
        can_invite: false,
        halt,
      }),
    ),
    http.delete("/api/v1/admin/halt", async ({ request, response }) => {
      released.push((await request.json()).reason);
      return response(204).empty();
    }),
  );
  return released;
}

test("a factory admin sees the halt and releases it with a reason", async () => {
  const released = serve(HALT, true);
  renderWithRouter(<HaltBanner />);

  const banner = await screen.findByRole("status");
  expect(within(banner).getByText(/a bad release/)).toBeInTheDocument();
  fireEvent.click(within(banner).getByRole("button", { name: "Release" }));
  const form = screen.getByRole("form", { name: "Release the factory" });
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "fixed" } });
  fireEvent.click(within(form).getByRole("button", { name: "Release" }));

  await screen.findByRole("status");
  await expect.poll(() => released).toEqual(["fixed"]);
});

test("anyone else sees the halt without Release", async () => {
  serve(HALT, false);
  renderWithRouter(<HaltBanner />);

  const banner = await screen.findByRole("status");
  expect(within(banner).getByText("The factory is halted")).toBeInTheDocument();
  expect(within(banner).queryByRole("button")).toBeNull();
});

test("nothing shows while the factory runs", async () => {
  serve(null, true);
  renderWithRouter(<HaltBanner />);

  await expect.poll(() => screen.queryByRole("status")).toBeNull();
  expect(screen.queryByText(/halted/)).toBeNull();
});
