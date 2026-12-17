import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { AdminPage } from "@/routes/admin";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Admin's Kill switch: the halt's state with Halt or Release, each asking why, and Stop all open runs with a reason.

const HALT: Schemas["HaltOut"] = {
  halted_at: "2026-12-13T10:00:00Z",
  set_by: "ada",
  reason: "a bad release",
};

function serve(initial: Schemas["HaltOut"] | null) {
  const state = { halt: initial, calls: [] as string[] };
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        factory_admin: true,
        can_invite: false,
        halt: state.halt,
      }),
    ),
    http.get("/api/v1/admin/halt", ({ response }) => response(200).json(state.halt)),
    http.put("/api/v1/admin/halt", async ({ request, response }) => {
      const { reason } = await request.json();
      state.calls.push(`halt ${reason}`);
      state.halt = { ...HALT, reason };
      return response(200).json(state.halt);
    }),
    http.delete("/api/v1/admin/halt", async ({ request, response }) => {
      state.calls.push(`release ${(await request.json()).reason}`);
      state.halt = null;
      return response(204).empty();
    }),
    http.post("/api/v1/admin/runs/stop", async ({ request, response }) => {
      state.calls.push(`stop ${(await request.json()).reason}`);
      return response(202).json({ stopped: ["r1", "r2"], failed: [] });
    }),
  );
  return state;
}

function submit(form: HTMLElement, reason: string, button: string) {
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: reason } });
  fireEvent.click(within(form).getByRole("button", { name: button }));
}

test("halting asks why, then shows who halted it, since when and why, and Release", async () => {
  const state = serve(null);
  renderWithRouter(<AdminPage page="kill-switch" />);

  const nav = await screen.findByRole("navigation", { name: "Admin" });
  expect(within(nav).getByRole("link", { name: "Kill switch" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  expect(await screen.findByText(/starts work as usual/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Halt" }));
  const form = screen.getByRole("form", { name: "Halt the factory" });
  expect(within(form).getByRole("button", { name: "Halt" })).toBeDisabled(); // a reason is required
  submit(form, "an incident", "Halt");

  await waitFor(() => {
    expect(screen.getByText("The factory is halted")).toBeInTheDocument();
  });
  expect(screen.getByText(/an incident/)).toBeInTheDocument();
  expect(screen.getByText(/by ada/)).toBeInTheDocument();
  expect(state.calls).toEqual(["halt an incident"]);
  expect(screen.getByRole("button", { name: "Release" })).toBeEnabled();
});

test("releasing asks why, and the factory runs again", async () => {
  const state = serve(HALT);
  renderWithRouter(<AdminPage page="kill-switch" />);

  fireEvent.click(await screen.findByRole("button", { name: "Release" }));
  submit(screen.getByRole("form", { name: "Release the factory" }), "fixed", "Release");

  expect(await screen.findByText(/starts work as usual/)).toBeInTheDocument();
  expect(state.calls).toEqual(["release fixed"]);
});

test("Stop all open runs asks a reason and says how many runs it asked", async () => {
  const state = serve(HALT);
  renderWithRouter(<AdminPage page="kill-switch" />);

  fireEvent.click(await screen.findByRole("button", { name: "Stop all open runs" }));
  submit(
    screen.getByRole("form", { name: "Stop all open runs" }),
    "an incident",
    "Stop all open runs",
  );

  await waitFor(() => {
    expect(screen.getByText(/Asked 2 runs to stop/)).toBeInTheDocument();
  });
  expect(state.calls).toEqual(["stop an incident"]);
});
