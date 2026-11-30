import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { FactorySettingsPage } from "@/routes/factory-settings";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

const SECRET = "fact_pool_s3cret"; // pragma: allowlist secret

function serve() {
  const tokens: Schemas["PoolTokenOut"][] = [
    {
      id: 1,
      pool: "docker",
      name: "old pc",
      created_at: "2026-11-01T00:00:00Z",
      last_used_at: null,
    },
  ];
  server.use(
    http.get("/api/v1/pools", ({ response }) =>
      response(200).json([{ name: "docker", kind: "docker", tokens: [...tokens] }]),
    ),
    http.post("/api/v1/pools/{pool}/tokens", async ({ request, params, response }) => {
      const { name } = await request.json();
      const record = {
        id: 2,
        pool: params.pool,
        name,
        created_at: "2026-11-30T00:00:00Z",
        last_used_at: null,
      };
      tokens.push(record);
      return response(201).json({ record, token: SECRET });
    }),
    http.delete("/api/v1/pools/{pool}/tokens/{token_id}", ({ params, response }) => {
      tokens.splice(
        tokens.findIndex((t) => t.id === Number(params.token_id)),
        1,
      );
      return response(204).empty();
    }),
  );
}

test("a new token is shown once with the runner command; a revoked one leaves the list", async () => {
  serve();
  renderWithQuery(<FactorySettingsPage />);

  const pool = await screen.findByRole("region", { name: /docker/ });
  fireEvent.change(within(pool).getByLabelText("New token name"), { target: { value: "new pc" } });
  fireEvent.click(within(pool).getByRole("button", { name: "Create token" }));

  expect(await within(pool).findByLabelText("Token")).toHaveTextContent(SECRET);
  expect(within(pool).getByLabelText("Runner command")).toHaveTextContent(
    `fact runner --api ${window.location.origin} --pool docker --token ${SECRET}`,
  );
  const list = within(pool).getByRole("list", { name: "Tokens of docker" });
  expect(await within(list).findByText("new pc")).toBeInTheDocument();
  expect(list).not.toHaveTextContent(SECRET);

  fireEvent.click(within(list).getByRole("button", { name: "Revoke old pc" }));
  await within(list).findByText("new pc");
  await expect.poll(() => within(list).queryByText("old pc")).toBeNull();
});
