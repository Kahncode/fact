import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { AdminPage } from "@/routes/admin";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Admin's pages, for a factory admin only: Invite beta-tester, listed when the factory can invite, and the Danger zone.

function serve(factoryAdmin: boolean, canInvite = false) {
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        author: "ada",
        factory_admin: factoryAdmin,
        can_invite: canInvite,
      }),
    ),
  );
}

test("a factory that cannot invite lists the Danger zone alone", async () => {
  serve(true);
  renderWithRouter(<AdminPage page="danger-zone" />);

  const nav = await screen.findByRole("navigation", { name: "Admin" });
  expect(within(nav).getAllByRole("link")).toHaveLength(1);
  expect(within(nav).getByRole("link", { name: "Danger zone" })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("anyone else gets no page", async () => {
  serve(false);
  renderWithRouter(<AdminPage page="danger-zone" />);

  expect(await screen.findByText("There is no page here")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Admin" })).toBeNull();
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
