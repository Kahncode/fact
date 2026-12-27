import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import {
  KRYOPC,
  PROJECT,
  STUDIO,
  pool,
  serve,
  type State,
} from "@/components/runners/runners.fixtures";
import { RunnersSection } from "@/components/runners/runners-section";
import { serveEditStart } from "@/test/chat-start";
import { projectProblem } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Settings' Runners section against the pools read, as a project admin sees it.

test("each runner shows how it runs the pool, its runs, version and sign-ins; Remove and Cancel revoke its token", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  expect(card).toHaveTextContent("2 runners connected");
  expect(card).toHaveTextContent("1 of 4 slots free");
  expect(card).toHaveTextContent("Priority 0 · 4 runs at most");
  const kryopc = within(card).getByRole("row", { name: /kryopc/ });
  const studio = within(card).getByRole("row", { name: /studio-mac/ });
  const waiting = within(card).getByRole("row", { name: /Waiting to connect/ });
  expect(kryopc).toHaveTextContent("Docker");
  expect(kryopc).toHaveTextContent("Samuel's PC · 0.15.0 · seen just now");
  expect(kryopc).toHaveTextContent("Connected");
  expect(within(kryopc).getByRole("link", { name: "8f2c41d0" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/8f2c41d0aaaa",
  );
  expect(kryopc).toHaveTextContent("Retry a failed push once");
  expect(studio).toHaveTextContent("Local");
  expect(kryopc).toHaveTextContent("Claude Code: subscription");
  expect(studio).toHaveTextContent("Claude Code: api key");
  expect(studio).toHaveTextContent("Codex: missing");

  fireEvent.click(within(studio).getByRole("button", { name: "Remove studio-mac" }));
  await expect.poll(() => state.calls).toEqual(["revoke 2"]);
  fireEvent.click(within(waiting).getByRole("button", { name: "Cancel Runner 4" }));

  await expect.poll(() => state.calls).toEqual(["revoke 2", "revoke 4"]);
});

test("a quiet project's runners are idle, whatever their heartbeat says, and need no reconnecting", async () => {
  const away = { ...KRYOPC, connected: false, free: 2, runs: [] };
  const held = { ...STUDIO, hold: "Its project is not served" };
  serve({ pools: [pool({ connections: [away, held], waiting: [] })], calls: [] });
  renderWithRouter(<RunnersSection project={{ ...PROJECT, paused: true, quiet: true }} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  expect(card).toHaveTextContent("so its runners are not serving it");
  expect(card).not.toHaveTextContent(/runners? connected|slots free|Disconnected|not served/i);
  const row = within(card).getByRole("row", { name: /kryopc/ });
  expect(row).toHaveTextContent("Idle");
  expect(row).toHaveTextContent("2 · 2 free");
  expect(within(row).queryByRole("button", { name: "kryopc" })).toBeNull();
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

test("a pool fact paused says what its machine lacks and to resume it once fixed", async () => {
  const pause = {
    pool: "acme/default",
    reason: "runner `studio-mac`: harness codex needs CODEX_API_KEY.",
    set_by: "fact",
    set_at: "2026-12-09T14:02:00Z",
    paused_until: null,
  };
  serve({ pools: [pool({ pause })], calls: [] });
  renderWithRouter(<RunnersSection project={PROJECT} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  expect(card).toHaveTextContent(/Paused by fact until a machine is set up/);
  expect(card).toHaveTextContent(
    "runner studio-mac: harness codex needs CODEX_API_KEY. Fix it on that machine, then resume the pool.",
  );
  expect(within(card).getByRole("button", { name: "Resume" })).toBeEnabled();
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

test("a config fact cannot read leaves no pool: the section says so and leads to Fix with AI", async () => {
  serve({ pools: [], calls: [] });
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) => response(200).json(PROJECT)),
    http.get("/api/v1/projects/{project}/problems", ({ response }) =>
      response(200).json([
        projectProblem({
          case: "config_refused",
          severity: "error",
          title: "fact cannot read `.fact/project.yaml` of acme",
          detail: "task_source.type: Field required",
          refusal: { class: "project", file: ".fact/project.yaml" },
        }),
      ]),
    ),
  );
  const sent = serveEditStart();
  renderWithRouter(<RunnersSection project={PROJECT} />);

  expect(await screen.findByText("No runner pool yet")).toBeInTheDocument();
  const fix = await screen.findByRole("button", { name: "Fix with AI" });
  await expect.poll(() => fix).toBeEnabled();
  fireEvent.click(fix);

  await expect
    .poll(() => sent)
    .toEqual([expect.stringContaining("task_source.type: Field required")]);
});

test("a runner whose slots other projects use too says so, without naming them", async () => {
  const state: State = {
    pools: [pool({ connections: [{ ...KRYOPC, shared: true }, STUDIO] })],
    calls: [],
  };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  expect(await screen.findByRole("row", { name: /kryopc/ })).toHaveTextContent(
    "shared with other projects",
  );
  expect(screen.getByRole("row", { name: /studio-mac/ })).not.toHaveTextContent("shared");
});
