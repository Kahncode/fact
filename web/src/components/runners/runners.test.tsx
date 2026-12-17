import { fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RunnersSection } from "@/components/runners/runners-section";
import { useLiveUpdates } from "@/lib/live-updates";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";
import { NO_TELEMETRY } from "@/test/fixtures";

// Settings' Runners section and Connect a runner against the pools read, as a project admin sees them.

type Pool = Schemas["RunnerPoolOut"];
type Runner = Schemas["RunnerOut"];

const SHA = "3e1f9c2";
const TOKEN = "fact_pool_6Qmk2Zt";

const KRYOPC: Runner = {
  token_id: 1,
  name: "Samuel's PC",
  machine_id: "kryopc",
  connected: true,
  type: "docker",
  slots: 2,
  free: 0,
  last_seen: new Date().toISOString(),
  version: "0.15.0",
  hold: null,
  missing_secrets: [],
  runs: [{ id: "8f2c41d0aaaa", task_key: "gh:acme/home#3", title: "Retry a failed push once" }],
};

const STUDIO: Runner = {
  ...KRYOPC,
  token_id: 2,
  name: "Studio",
  machine_id: "studio-mac",
  type: "local",
  free: 1,
  missing_secrets: ["CODEX_API_KEY"],
  runs: [],
};

const WAITING: Schemas["PoolTokenOut"] = {
  id: 4,
  pool: "acme/default",
  name: "Runner 4",
  created_at: "2026-12-09T10:00:00Z",
  last_used_at: null,
  machine_id: null,
};

function pool(over: Partial<Pool> = {}): Pool {
  return {
    name: "acme/default",
    pool_type: "docker",
    tokens: [],
    max_concurrent_runs: 4,
    hold: "",
    slots_held: 2,
    connections: [KRYOPC, STUDIO],
    waiting: [WAITING],
    ...over,
  };
}

const PROJECT = {
  name: "acme",
  home_repo: "acme/home",
  repositories: [{ full_name: "acme/home", role: "app", default_branch: "trunk", merge_order: 0 }],
  settings_lines: {},
} as unknown as Schemas["ProjectDetail"];

interface State {
  pools: Pool[];
  calls: string[];
}

function serve(state: State) {
  server.use(
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json(state.pools)),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json({ workflows: [], secrets: ["CLAUDE_CODE_OAUTH_TOKEN"] }),
    ),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.15.0",
        factory_sha: SHA,
        open: [],
        telemetry: NO_TELEMETRY,
      }),
    ),
    http.delete("/api/v1/pools/{project}/{pool}/tokens/{token_id}", ({ params, response }) => {
      state.calls.push(`revoke ${params.token_id}`);
      return response(204).empty();
    }),
    http.post("/api/v1/pools/{project}/{pool}/tokens", async ({ request, response }) => {
      const { name } = await request.json();
      state.calls.push(`token ${name}`);
      const record = { ...WAITING, id: 9, name };
      return response(201).json({ record, token: TOKEN });
    }),
    http.put("/api/v1/pools/{project}/{pool}/pause", async ({ request, response }) => {
      const body = await request.json();
      state.calls.push(`pause ${JSON.stringify(body)}`);
      const pause = {
        pool: "acme/default",
        reason: body.reason,
        set_by: "person samuel",
        set_at: "2026-12-09T14:02:00Z",
        paused_until: null,
      };
      state.pools = [pool({ pause })];
      return response(200).json({ pause, changed: true });
    }),
    http.delete("/api/v1/pools/{project}/{pool}/pause", ({ response }) => {
      state.calls.push("resume");
      state.pools = [pool()];
      return response(204).empty();
    }),
  );
}

test("each runner shows how it runs the pool, its runs, version and hold; Remove and Cancel revoke its token", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  expect(card).toHaveTextContent("2 runners connected");
  expect(card).toHaveTextContent("1 of 4 slots free");
  const kryopc = within(card).getByRole("row", { name: /kryopc/ });
  const studio = within(card).getByRole("row", { name: /studio-mac/ });
  const waiting = within(card).getByRole("row", { name: /Waiting to connect/ });
  expect(kryopc).toHaveTextContent("Docker");
  expect(kryopc).toHaveTextContent("0.15.0");
  expect(kryopc).toHaveTextContent("Connected");
  expect(within(kryopc).getByRole("link", { name: "8f2c41d0" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/8f2c41d0aaaa",
  );
  expect(kryopc).toHaveTextContent("Retry a failed push once");
  expect(studio).toHaveTextContent("Local");
  expect(studio).toHaveTextContent("Missing CODEX_API_KEY");

  fireEvent.click(within(studio).getByRole("button", { name: "Remove" }));
  fireEvent.click(within(waiting).getByRole("button", { name: "Cancel" }));

  await expect.poll(() => state.calls).toEqual(["revoke 2", "revoke 4"]);
});

test("Pause takes a reason and no end; Resume clears it", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  fireEvent.click(within(card).getByRole("button", { name: "Pause" }));
  fireEvent.change(within(card).getByLabelText("Why pause it"), {
    target: { value: "Holding nightly runs" },
  });
  fireEvent.click(within(card).getByRole("button", { name: "Pause" }));

  expect(await within(card).findByText(/Paused by a person · samuel/)).toBeInTheDocument();
  expect(card).toHaveTextContent("Paused: “Holding nightly runs” Runs already going carry on");
  fireEvent.click(within(card).getByRole("button", { name: "Resume" }));

  await expect
    .poll(() => state.calls)
    .toEqual(['pause {"reason":"Holding nightly runs"}', "resume"]);
});

test("a pool with no runner shows the factory sketch and Connect a runner", async () => {
  serve({ pools: [pool({ connections: [], waiting: [] })], calls: [] });
  const { container } = renderWithRouter(<RunnersSection project={PROJECT} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  expect(card).toHaveTextContent("No runner connected");
  expect(card).toHaveTextContent("No runner yet");
  expect(container.querySelector('[data-sketch="factory"]')).not.toBeNull();
  expect(within(card).getByRole("button", { name: "Connect a runner" })).toBeEnabled();
});

/** The page's stream, as the shell opens it for a project's pages. */
function Live({ children }: { children: React.ReactNode }) {
  useLiveUpdates(["project:acme"]);
  return children;
}

test("Connect a runner shows the command with a new token once, then Connected at the runner's first heartbeat", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  let hint: (() => void) | undefined;
  server.use(
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      hint = () => {
        client.send({ data: JSON.stringify({ type: "project", id: "1", project: "acme" }) });
      };
      client.send({ retry: 10_000 });
    }),
  );
  renderWithRouter(
    <Live>
      <RunnersSection project={PROJECT} />
    </Live>,
  );

  const card = await screen.findByRole("region", { name: "Pool default" });
  fireEvent.click(within(card).getByRole("button", { name: "Connect a runner" }));

  const panel = await screen.findByRole("region", { name: "Connect a runner to acme / default" });
  const command = await within(panel).findByLabelText("The command");
  expect(command).toHaveTextContent(
    `uv tool install "fact-cli @ git+https://github.com/Kahncode/fact@${SHA}#subdirectory=cli"`,
  );
  expect(command.textContent).toContain(
    `fact runner join --api ${window.location.origin} --pool acme/default --token ${TOKEN}`,
  );
  expect(command.textContent).not.toContain("--type");
  expect(state.calls).toEqual(["token Runner 4"]); // made once, named past its runners and tokens
  expect(within(panel).getByLabelText("The secrets").textContent).toBe("CLAUDE_CODE_OAUTH_TOKEN=");
  expect(within(panel).getByRole("status")).toHaveTextContent("Waiting for the first heartbeat");

  state.pools = [
    pool({ connections: [KRYOPC, STUDIO, { ...KRYOPC, token_id: 9, machine_id: "new-pc" }] }),
  ];
  await expect.poll(() => hint).toBeDefined();
  hint?.();

  await expect
    .poll(() => within(panel).getByRole("status").textContent, { timeout: 3000 })
    .toBe("Connected: new-pc, 2 slots.");
  expect(state.calls).toEqual(["token Runner 4"]);
});

test("a machine already running a runner gets the join line alone, and each OS names its own .env", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);
  fireEvent.click(await screen.findByRole("button", { name: "Connect a runner" }));
  const panel = await screen.findByRole("region", { name: "Connect a runner to acme / default" });
  await within(panel).findByLabelText("The command");

  fireEvent.click(within(panel).getByRole("radio", { name: /already running a fact runner/ }));

  expect(within(panel).getByLabelText("The command").textContent).toBe(
    `fact runner join --api ${window.location.origin} --pool acme/default --token ${TOKEN}`,
  );
  expect(within(panel).queryByRole("list", { name: "Requirements" })).not.toBeInTheDocument();
  expect(state.calls).toEqual(["token Runner 4"]); // the same token, not a second one

  fireEvent.click(within(panel).getByRole("tab", { name: "Linux" }));
  expect(panel).toHaveTextContent("~/.local/share/fact/.env");
  fireEvent.click(within(panel).getByRole("tab", { name: "Windows" }));
  expect(panel).toHaveTextContent("%LOCALAPPDATA%\\fact\\.env");
  expect(panel).toHaveTextContent("%LOCALAPPDATA%\\fact\\pools\\acme.default.env");
});

test("a Linux server gets the sudo block for the account named, then the install as that account", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);
  fireEvent.click(await screen.findByRole("button", { name: "Connect a runner" }));
  const panel = await screen.findByRole("region", { name: "Connect a runner to acme / default" });
  await within(panel).findByLabelText("The command");

  fireEvent.click(within(panel).getByRole("radio", { name: /A Linux server/ }));
  const account = within(panel).getByLabelText("Account for the runner");
  fireEvent.change(account, { target: { value: "factor" } });

  const setup = within(panel).getByLabelText("The server setup");
  expect(setup.textContent).toContain("useradd --create-home --shell /bin/bash factor;");
  expect(setup.textContent).toContain("usermod -aG docker factor &&");
  expect(setup.textContent).toContain("loginctl enable-linger factor");
  expect(within(panel).getByLabelText("The account switch").textContent).toBe("sudo -iu factor");
  const lines = within(panel).getByLabelText("The command").textContent.split("\n");
  expect(lines[1]).toContain("astral.sh/uv/install.sh");
  expect(lines[2]).toContain("claude.ai/install.sh");
  expect(lines.at(-1)).toContain(`--token ${TOKEN}`);
  expect(within(panel).getByLabelText("The secrets file").textContent).toBe(
    "nano ~/.local/share/fact/.env",
  );

  // another agent adds its secret; the sandbox image has it, so the server installs nothing for it
  fireEvent.click(within(panel).getByRole("checkbox", { name: "Codex" }));
  expect(within(panel).getByLabelText("The secrets").textContent).toBe(
    "CLAUDE_CODE_OAUTH_TOKEN=\nCODEX_API_KEY=",
  );
  expect(within(panel).getByLabelText("The command").textContent).not.toContain("codex");
  expect(within(panel).getByRole("checkbox", { name: /Claude Code/ })).toBeDisabled();

  // a name that is no account never reaches a command run with sudo
  fireEvent.change(account, { target: { value: "x; reboot" } });

  expect(within(panel).getByRole("alert")).toHaveTextContent("Use lowercase letters");
  expect(panel).not.toHaveTextContent("reboot");
  expect(state.calls).toEqual(["token Runner 4"]);
});
