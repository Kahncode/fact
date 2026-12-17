import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { UserMenu } from "@/components/shell/user-menu";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("Invite someone sends the address, says who was invited and empties the field for another", async () => {
  const sent: unknown[] = [];
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({
        auth_class: "user",
        name: "Ada",
        factory_admin: true,
        can_invite: true,
      }),
    ),
    http.post("/api/v1/invitations", async ({ request, response }) => {
      sent.push(await request.json());
      return response(200).json({ account_created: true });
    }),
  );
  renderWithRouter(<UserMenu />);
  fireEvent.click(await screen.findByRole("button", { name: "Account menu, Ada" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Invite someone" }));

  const dialog = screen.getByRole("dialog", { name: "Invite someone" });
  const field = within(dialog).getByLabelText(/^Email/);
  expect(field).toHaveFocus();
  fireEvent.change(field, { target: { value: " grace@example.com " } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));

  expect(await within(dialog).findByRole("status")).toHaveTextContent(
    "Invitation sent to grace@example.com.",
  );
  expect(sent).toEqual([{ email: "grace@example.com" }]);
  expect(field).toHaveValue("");
});
