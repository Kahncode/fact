import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { AdminPage } from "@/routes/admin";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Admin's pages, for a factory admin only: Pools (the factory's own pools in the Runners section's cards) and Invite
// beta-tester, listed when the factory can invite.

const KRYOPC: Schemas["RunnerOut"] = {
  token_id: 1,
  name: "Samuel's PC",
  machine_id: "kryopc",
  connected: true,
  type: "docker",
  slots: 2,
  free: 1,
  shared: false,
  last_seen: new Date().toISOString(),
  version: "0.15.0",
  hold: null,
  missing_secrets: [],
  runs: [],
};

const DOCKER: Schemas["RunnerPoolOut"] = {
  name: "_factory/docker",
  pool_type: "docker",
  tokens: [],
  max_concurrent_runs: 2,
  hold: "",
  slots_held: 1,
  connections: [KRYOPC],
  waiting: [],
};

function serve(factoryAdmin: boolean, canInvite = false) {
  const asked: string[] = [];
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        factory_admin: factoryAdmin,
        can_invite: canInvite,
      }),
    ),
    http.get("/api/v1/pools/{project}", ({ params, response }) => {
      asked.push(params.project);
      return response(200).json([DOCKER]);
    }),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json({ workflows: [], secrets: [] }),
    ),
  );
  return asked;
}

test("a factory admin sees the factory's pools, their runners and actions", async () => {
  const asked = serve(true);
  renderWithRouter(<AdminPage page="pools" />);

  expect(await screen.findByRole("heading", { name: "Admin" })).toBeInTheDocument();
  const nav = screen.getByRole("navigation", { name: "Admin" });
  expect(within(nav).getByRole("link", { name: "Pools" })).toHaveAttribute("aria-current", "page");
  // a factory that cannot invite lists no Invite beta-tester
  expect(within(nav).queryByRole("link", { name: "Invite beta-tester" })).toBeNull();
  const pool = await screen.findByRole("region", { name: "Pool docker" });
  expect(within(pool).getByText("kryopc")).toBeInTheDocument();
  for (const action of ["Pause", "Connect a runner", "Remove"]) {
    expect(within(pool).getByRole("button", { name: action })).toBeEnabled();
  }
  expect(asked).toContain("_factory");
});

test("anyone else gets no page", async () => {
  const asked = serve(false);
  renderWithRouter(<AdminPage page="pools" />);

  expect(await screen.findByText("There is no page here")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Admin" })).toBeNull();
  expect(asked).toEqual([]);
});

test("Invite beta-tester sends the address, says who was invited and empties the field for another", async () => {
  serve(true, true);
  const sent: unknown[] = [];
  server.use(
    http.post("/api/v1/invitations", async ({ request, response }) => {
      sent.push(await request.json());
      return response(200).json({ account_created: true });
    }),
  );
  renderWithRouter(<AdminPage page="invite" />);

  const nav = await screen.findByRole("navigation", { name: "Admin" });
  expect(within(nav).getByRole("link", { name: "Invite beta-tester" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const field = screen.getByLabelText(/^Email/);
  fireEvent.change(field, { target: { value: " grace@example.com " } });
  fireEvent.click(screen.getByRole("button", { name: "Send invitation" }));

  expect(await screen.findByRole("status")).toHaveTextContent(
    "Invitation sent to grace@example.com.",
  );
  expect(sent).toEqual([{ email: "grace@example.com" }]);
  expect(field).toHaveValue("");
});
