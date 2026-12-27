import { fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { expect, test, vi } from "vitest";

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
import { server } from "@/test/server";

// the stream's hints refetch at the end of a window: a short one here, their real lengths are
// `live-updates.refetch.test.tsx`'s
vi.mock("@/lib/refresh-times", async (original) => ({
  ...(await original<object>()),
  WINDOW_MS: { chat: 20, open: 20, count: 20, list: 20, insights: 20 },
}));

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
  expect(within(panel).getByRole("status")).toHaveTextContent("Waiting for your runner to connect");

  state.pools = [
    pool({
      connections: [
        KRYOPC,
        STUDIO,
        { ...KRYOPC, token_id: 9, machine_id: "new-pc", serving_state: "loading" },
      ],
    }),
  ];
  await expect.poll(() => hint).toBeDefined();
  hint?.();

  await expect
    .poll(() => within(panel).getAllByRole("status")[0]?.textContent)
    .toBe("Connected: new-pc, 2 slots.");
  expect(panel).toHaveTextContent("Loading the project on it.");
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

test("a local factory gives the command of fact dev's runner alone, with nothing to install", async () => {
  const state: State = { pools: [pool()], calls: [], local: true };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);
  fireEvent.click(await screen.findByRole("button", { name: "Connect a runner" }));
  const panel = await screen.findByRole("region", { name: "Connect a runner to acme / default" });

  expect((await within(panel).findByLabelText("The command")).textContent).toBe(
    `uv run fact runner join --dev --pool acme/default --token ${TOKEN}`,
  );
  expect(
    within(panel)
      .getAllByRole("heading")
      .map((h) => h.textContent),
  ).toEqual(["Connect a runner to acme / default", "Join this pool", "Waiting for your runner"]);
  expect(within(panel).queryByRole("radio")).not.toBeInTheDocument();
  expect(panel).toHaveTextContent("uv run fact dev");
  expect(panel).not.toHaveTextContent(/fact runner (start|status)/);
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

test("renaming the runner keeps the token its command has", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);
  fireEvent.click(await screen.findByRole("button", { name: "Connect a runner" }));
  const panel = await screen.findByRole("region", { name: "Connect a runner to acme / default" });
  await within(panel).findByLabelText("The command");

  const name = within(panel).getByLabelText("Name this runner");
  fireEvent.change(name, { target: { value: "liquid" } });
  fireEvent.blur(name);

  await expect.poll(() => state.calls).toEqual(["token Runner 4", "rename 9 liquid"]);
  expect(within(panel).getByLabelText("The command").textContent).toContain(TOKEN);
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
  expect(setup.textContent).toContain("grep -q '^factor:' /etc/subuid");
  expect(setup.textContent).toContain("loginctl enable-linger factor");
  expect(within(panel).getByLabelText("The account switch").textContent).toBe("sudo -iu factor");
  const lines = within(panel).getByLabelText("The command").textContent.split("\n");
  const at = (text: string) => lines.findIndex((line) => line.includes(text));
  expect(at("dockerd-rootless-setuptool.sh install")).toBeGreaterThan(-1);
  expect(at("astral.sh/uv/install.sh")).toBeGreaterThan(
    at("dockerd-rootless-setuptool.sh install"),
  );
  expect(at("uv tool install")).toBeGreaterThan(at("astral.sh/uv/install.sh"));
  expect(lines.at(-1)).toContain(`--token ${TOKEN}`);

  expect(within(panel).getByRole("link", { name: "Rootless mode" })).toHaveAttribute(
    "href",
    "https://docs.docker.com/engine/security/rootless/",
  );

  // a name that is no account never reaches a command run with sudo
  fireEvent.change(account, { target: { value: "x; reboot" } });

  expect(within(panel).getByRole("alert")).toHaveTextContent("Use lowercase letters");
  expect(panel).not.toHaveTextContent("reboot");
  expect(state.calls).toEqual(["token Runner 4"]);
});
