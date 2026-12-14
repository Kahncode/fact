import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { AdminPage } from "@/routes/admin";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Admin's Pools: the factory's own pools in the Runners section's cards, for a factory admin only.

const KRYOPC: Schemas["RunnerOut"] = {
  token_id: 1,
  name: "Samuel's PC",
  machine_id: "kryopc",
  connected: true,
  type: "docker",
  slots: 2,
  free: 1,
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

function serve(factoryAdmin: boolean) {
  const asked: string[] = [];
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({ auth_class: "user", factory_admin: factoryAdmin }),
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

test("a local admin can save Ollama as the provider for future runs", async () => {
  serve(true);
  const saved: Schemas["AgentSelection"][] = [];
  const options: Schemas["AgentOption"][] = [
    { provider: "configured", label: "Instance configuration", editable_model: false },
    { provider: "openai", label: "OpenAI (GPT)", editable_model: true },
    { provider: "ollama", label: "Ollama (local)", editable_model: true },
    {
      provider: "team",
      label: "Team coding agent",
      default_model: "team-model",
      editable_model: false,
    },
  ];
  server.use(
    http.get("/api/v1/admin/agent", ({ response }) =>
      response(200).json({ provider: "configured", model: null, editable: true, options }),
    ),
    http.put("/api/v1/admin/agent", async ({ request, response }) => {
      const body = await request.json();
      saved.push(body);
      return response(200).json({ ...body, editable: true, options });
    }),
  );
  renderWithRouter(<AdminPage page="agents" />);

  const provider = await screen.findByLabelText("Provider");
  expect(within(provider).getByRole("option", { name: "Team coding agent" })).toBeInTheDocument();
  fireEvent.change(provider, { target: { value: "ollama" } });
  fireEvent.change(screen.getByLabelText("Model"), { target: { value: "qwen3.8:latest" } });
  fireEvent.click(screen.getByRole("button", { name: "Save agent" }));

  await waitFor(() => {
    expect(saved).toEqual([{ provider: "ollama", model: "qwen3.8:latest" }]);
    expect(screen.getByRole("button", { name: "Save agent" })).toBeDisabled();
  });
});
