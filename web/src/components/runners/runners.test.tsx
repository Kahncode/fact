import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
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
import { projectProblem } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Settings' Runners section against the pools read, as a project admin sees it.

test("each runner shows its slots, runs and a missing sign-in, its details on demand; Remove and Cancel revoke its token", async () => {
  const state: State = { pools: [pool()], calls: [] };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  expect(card).toHaveTextContent("1 of 4 slots free");
  expect(card).toHaveTextContent("4 runs at most");
  expect(card).not.toHaveTextContent("Priority"); // at its default
  const kryopc = within(card).getByRole("listitem", { name: "kryopc" });
  const studio = within(card).getByRole("listitem", { name: "studio-mac" });
  const waiting = within(card).getByRole("listitem", { name: "Runner 4" });
  expect(waiting).toHaveTextContent("Waiting to connect");
  expect(kryopc).toHaveTextContent("0 of 2 slots free");
  expect(kryopc).toHaveTextContent("Connected");
  expect(within(kryopc).getByRole("link", { name: "8f2c41d0" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/8f2c41d0aaaa",
  );
  expect(kryopc).toHaveTextContent("Retry a failed push once");
  expect(studio).toHaveTextContent("Codex: missing");
  expect(kryopc).not.toHaveTextContent("Claude Code: subscription");
  fireEvent.click(within(kryopc).getByRole("button", { name: "Details of kryopc" }));
  expect(within(kryopc).getByLabelText("Name")).toHaveTextContent("Samuel's PC");
  expect(within(kryopc).getByLabelText("Runs as")).toHaveTextContent("Docker");
  expect(within(kryopc).getByLabelText("Harnesses")).toHaveTextContent("Claude Code: subscription");
  expect(within(kryopc).getByLabelText("fact version")).toHaveTextContent("0.15.0");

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
  expect(card).toHaveTextContent("so the runners are not serving it");
  expect(card).not.toHaveTextContent(/Disconnected|not served/i);
  const row = within(card).getByRole("listitem", { name: "kryopc" });
  expect(row).toHaveTextContent("Idle");
  expect(row).toHaveTextContent("2 of 2 slots free");
  expect(within(row).queryByRole("button", { name: "kryopc" })).toBeNull();
});

test("a runner that could not load the project says so in its chip, and why under its row", async () => {
  const hold = "could not get the acme project running, trying again shortly: no space left";
  const broke = { ...STUDIO, serving_state: "failed" as const, hold };
  serve({ pools: [pool({ connections: [broke], waiting: [] })], calls: [] });
  renderWithRouter(<RunnersSection project={PROJECT} />);

  const row = await screen.findByRole("listitem", { name: "studio-mac" });
  expect(within(row).getByText("Failed to load")).toBeInTheDocument();
  expect(
    within(row)
      .getByText(/no space left/)
      .closest("[data-tone]"),
  ).toHaveAttribute("data-tone", "error");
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
  expect(card).toHaveTextContent(
    "Paused: “Holding nightly runs” Runs already going stop at their next step",
  );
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

test("a refused Resume says why on the pool's card", async () => {
  const pause = {
    pool: "acme/default",
    reason: "Holding nightly runs",
    set_by: "samuel",
    set_at: "2026-12-09T14:02:00Z",
    paused_until: null,
  };
  serve({ pools: [pool({ pause })], calls: [] });
  server.use(
    http.untyped.delete("/api/v1/pools/:project/:pool/pause", () =>
      HttpResponse.json({ detail: "the pool is gone" }, { status: 409 }),
    ),
  );
  renderWithRouter(<RunnersSection project={PROJECT} />);

  const card = await screen.findByRole("region", { name: "Pool default" });
  fireEvent.click(within(card).getByRole("button", { name: "Resume" }));

  expect(await within(card).findByRole("alert")).toHaveTextContent(
    "Could not resume it: the pool is gone",
  );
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

test("a config fact cannot read leaves no pool: the section says so and leads to Fix", async () => {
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
  renderWithRouter(<RunnersSection project={PROJECT} />);

  expect(await screen.findByText("No runner pool yet")).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Fix" })).toBeEnabled();
});

test("a runner whose slots other projects use too says so, without naming them", async () => {
  const state: State = {
    pools: [pool({ connections: [{ ...KRYOPC, shared: true }, STUDIO] })],
    calls: [],
  };
  serve(state);
  renderWithRouter(<RunnersSection project={PROJECT} />);

  expect(await screen.findByRole("listitem", { name: "kryopc" })).toHaveTextContent(
    "shared with other projects",
  );
  expect(screen.getByRole("listitem", { name: "studio-mac" })).not.toHaveTextContent("shared");
});
