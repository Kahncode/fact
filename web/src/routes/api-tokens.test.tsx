import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ApiTokensPage } from "@/routes/api-tokens";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

type Token = Schemas["ApiTokenOut"];

const SECRET = "fact_api_EXAMPLE-not-a-real-token";

function token(over: Partial<Token>): Token {
  return {
    id: 1,
    name: "Claude diagnosis",
    write: false,
    admin: true,
    created_at: "2026-12-01T10:00:00Z",
    expires_at: "2099-01-01T10:00:00Z",
    expired: false,
    last_used_at: null,
    ...over,
  };
}

function serve(tokens: Token[], adminOffered: boolean) {
  const revoked: number[] = [];
  const created: Schemas["ApiTokenCreate"][] = [];
  server.use(
    http.get("/api/v1/account/api-tokens", ({ response }) =>
      response(200).json({
        tokens: tokens.filter((t) => !revoked.includes(t.id)),
        admin_offered: adminOffered,
      }),
    ),
    http.delete("/api/v1/account/api-tokens/{api_token_id}", ({ params, response }) => {
      revoked.push(Number(params.api_token_id));
      return response(204).empty();
    }),
    http.post("/api/v1/account/api-tokens", async ({ request, response }) => {
      const body = await request.json();
      created.push(body);
      return response(201).json({ record: token({ id: 9, name: body.name }), token: SECRET });
    }),
  );
  return { revoked, created };
}

test("each token says its rights; Revoke asks first, Remove of an expired one does not", async () => {
  const { revoked } = serve(
    [token({}), token({ id: 2, name: "Old laptop", admin: false, expired: true })],
    false,
  );
  renderWithQuery(<ApiTokensPage />);
  const table = await screen.findByRole("table", { name: "Your API tokens" });
  const live = within(table).getByRole("row", { name: /Claude diagnosis/ });
  const old = within(table).getByRole("row", { name: /Old laptop/ });
  expect(live).toHaveTextContent("ReadAdmin");
  expect(old).toHaveTextContent("Expired");

  fireEvent.click(within(old).getByRole("button", { name: "Remove" }));
  await waitFor(() => {
    expect(within(table).getAllByRole("row")).toHaveLength(2);
  });
  expect(revoked).toEqual([2]);

  fireEvent.click(within(live).getByRole("button", { name: "Revoke" }));
  const confirm = screen.getByRole("dialog", { name: "Revoke Claude diagnosis?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Revoke token" }));
  expect(await screen.findByText("No API tokens yet")).toBeInTheDocument();
  expect(revoked).toEqual([2, 1]);
});

test.each([
  ["offers Admin to a person with an admin right", true],
  ["offers no Admin to anyone else", false],
])("Create token %s, then shows the token once", async (_, adminOffered) => {
  const { created } = serve([], adminOffered);
  renderWithQuery(<ApiTokensPage />);
  await screen.findByText("No API tokens yet");
  fireEvent.click(screen.getByRole("button", { name: "Create token" }));
  const dialog = screen.getByRole("dialog", { name: "Create token" });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "Name" }), {
    target: { value: "Nightly" },
  });
  fireEvent.click(within(dialog).getByRole("radio", { name: /Read and write/ }));
  const admin = within(dialog).queryByRole("checkbox", { name: /Admin/ });
  expect(admin !== null).toBe(adminOffered);
  if (admin) fireEvent.click(admin);
  fireEvent.click(within(dialog).getByRole("button", { name: "Create token" }));

  const shown = await screen.findByRole("dialog", { name: "Nightly" });
  expect(within(shown).getByLabelText("The token")).toHaveTextContent(SECRET);
  expect(created).toEqual([{ name: "Nightly", write: true, admin: adminOffered, days: 90 }]);
  fireEvent.click(within(shown).getByRole("button", { name: "Done" }));
  expect(screen.queryByText(SECRET)).toBeNull();
});

test("a list that did not load and a refused revoke each say the API's reason", async () => {
  serve([token({})], false);
  server.use(
    http.get(
      "/api/v1/account/api-tokens",
      ({ response }) =>
        response.untyped(HttpResponse.json({ detail: "the database is down" }, { status: 503 })),
      { once: true },
    ),
    http.delete("/api/v1/account/api-tokens/{api_token_id}", ({ response }) =>
      response.untyped(HttpResponse.json({ detail: "the factory is halted" }, { status: 409 })),
    ),
  );
  renderWithQuery(<ApiTokensPage />);
  const failed = await screen.findByRole("alert");
  expect(failed).toHaveTextContent("Could not load your API tokens: the database is down");

  fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
  fireEvent.click(await screen.findByRole("button", { name: "Revoke" }));
  fireEvent.click(screen.getByRole("button", { name: "Revoke token" }));
  expect(
    await screen.findByText("Could not revoke the token: the factory is halted"),
  ).toHaveAttribute("role", "alert");
});
