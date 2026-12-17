import { fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { expect, test } from "vitest";

import {
  KRYOPC,
  PROJECT,
  SHA,
  STUDIO,
  TOKEN,
  pool,
  serve,
  type State,
} from "@/components/runners/runners.fixtures";
import { RunnersSection } from "@/components/runners/runners-section";
import { useLiveUpdates } from "@/lib/live-updates";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Connect a runner, opened from Settings' Runners section, as a project admin sees it.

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
  expect(panel).toHaveTextContent("It then asks the rest in the terminal");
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

test("a machine already running a runner gets the join line alone", async () => {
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
});

test("a token waiting to connect opens Connect a runner from its row, a new token taking its place", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  fireEvent.click(await screen.findByText("Waiting to connect")); // anywhere in the row

  const panel = await screen.findByRole("region", { name: "Connect a runner to acme / default" });
  expect((await within(panel).findByLabelText("The command")).textContent).toContain(TOKEN);
  expect(panel).toHaveTextContent("The one made before no longer works.");
  await expect.poll(() => state.calls).toEqual(["token Runner 4", "revoke 4"]);
});

test("renaming the runner hides the command until its new token is there, then says the earlier one stopped working", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);
  fireEvent.click(await screen.findByRole("button", { name: "Connect a runner" }));
  const panel = await screen.findByRole("region", { name: "Connect a runner to acme / default" });
  await within(panel).findByLabelText("The command");
  expect(panel).not.toHaveTextContent("The one made before no longer works.");
  let answer: (() => void) | undefined;
  const held = new Promise<void>((resolve) => {
    answer = resolve;
  });
  server.use(
    http.post("/api/v1/pools/{project}/{pool}/tokens", async ({ response }) => {
      await held;
      const record = {
        id: 10,
        pool: "acme/default",
        name: "liquid",
        created_at: "2026-12-09T10:00:00Z",
        last_used_at: null,
        machine_id: null,
      };
      return response(201).json({ record, token: "fact_pool_renamed" });
    }),
  );

  const name = within(panel).getByLabelText("Name this runner");
  fireEvent.change(name, { target: { value: "liquid" } });
  fireEvent.blur(name);

  await expect.poll(() => within(panel).queryByLabelText("The command")).toBeNull();
  answer?.();
  const command = await within(panel).findByLabelText("The command");
  expect(command.textContent).toContain("fact_pool_renamed");
  expect(panel).toHaveTextContent("The one made before no longer works.");
  await expect.poll(() => state.calls).toEqual(["token Runner 4", "revoke 9"]);
});

test("a Disconnected runner's row says how to start it; its token is replaced only by Set it up again", async () => {
  const gone = { ...STUDIO, connected: false };
  const state: State = { pools: [pool({ connections: [KRYOPC, gone] })], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  expect(await screen.findByText("kryopc")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "kryopc" })).not.toBeInTheDocument(); // connected
  fireEvent.click(screen.getByRole("button", { name: "studio-mac" }));

  const panel = await screen.findByRole("region", { name: "Reconnect studio-mac" });
  expect(panel).toHaveTextContent("fact runner start");
  expect(state.calls).toEqual([]);
  fireEvent.click(within(panel).getByRole("button", { name: "Set it up again" }));

  const connect = await screen.findByRole("region", { name: "Connect a runner to acme / default" });
  const command = await within(connect).findByLabelText("The command");
  expect(command.textContent).toMatch(/--type local$/); // as the machine ran the pool
  await expect.poll(() => state.calls).toEqual(["token Studio", "revoke 2"]);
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
  expect(lines[2]).toContain("uv tool install");
  expect(lines.at(-1)).toContain(`--token ${TOKEN}`);

  // a name that is no account never reaches a command run with sudo
  fireEvent.change(account, { target: { value: "x; reboot" } });

  expect(within(panel).getByRole("alert")).toHaveTextContent("Use lowercase letters");
  expect(panel).not.toHaveTextContent("reboot");
  expect(state.calls).toEqual(["token Runner 4"]);
});
