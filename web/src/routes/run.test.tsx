import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { Harness, RUN, serve } from "@/routes/run.fixtures";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("Stop asks for a reason and sends it", async () => {
  const posts = serve();
  renderWithRouter(<Harness />);

  fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
  const form = screen.getByRole("form", { name: "Stop run" });
  const confirm = within(form).getByRole("button", { name: "Stop run" });
  expect(confirm).toBeDisabled();
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "newer workflow" } });
  fireEvent.click(confirm);

  expect(await screen.findByText(/Stopping: the run ends stopped/)).toBeInTheDocument();
  expect(posts).toEqual([{ path: "stop", body: { reason: "newer workflow", force: false } }]);
});

test("Terminate at once needs no reason: the field goes and an empty reason is sent", async () => {
  const posts = serve();
  renderWithRouter(<Harness />);

  fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
  const form = screen.getByRole("form", { name: "Stop run" });
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "typed first" } });
  fireEvent.click(within(form).getByRole("checkbox"));
  expect(within(form).queryByRole("textbox")).not.toBeInTheDocument();
  fireEvent.click(within(form).getByRole("button", { name: "Stop run" }));

  expect(await screen.findByText(/Stopped at once/)).toBeInTheDocument();
  expect(posts).toEqual([{ path: "stop", body: { reason: "", force: true } }]);
});

test("an added instruction shows queued until a step takes it", async () => {
  const posts = serve();
  renderWithRouter(<Harness />);

  fireEvent.click(await screen.findByRole("button", { name: "Add instruction" }));
  const form = screen.getByRole("form", { name: "Add instruction" });
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "use the fixture" } });
  fireEvent.click(within(form).getByRole("button", { name: "Send instruction" }));

  const shown = await screen.findByRole("region", { name: "Queued instructions" });
  expect(shown).toHaveTextContent("Queued for the next agent step");
  expect(shown).toHaveTextContent("use the fixture");
  expect(posts).toEqual([{ path: "instructions", body: { text: "use the fixture" } }]);
});

test("the queued card lists only queued instructions, one card each, oldest first, scrolling long lines", async () => {
  const trace =
    'Traceback (most recent call last):\n  File "/workspace/src/a/very/long/path/widget.py", line 12';
  serve(
    [],
    [
      {
        id: "i1",
        text: "taken already",
        author: "octo",
        at: "2026-11-01T10:20:00Z",
        state: "delivered",
        delivery: "running_session",
        stage_id: "implement",
      },
      { id: "i2", text: trace, author: "octo", at: "2026-11-01T10:21:00Z", state: "queued" },
      { id: "i3", text: "no new deps", author: "ada", at: "2026-11-01T10:22:00Z", state: "queued" },
    ],
  );
  renderWithRouter(<Harness />);

  const queued = await screen.findByRole("region", { name: "Queued instructions" });
  const cards = within(queued).getAllByRole("listitem");
  expect(cards).toHaveLength(2); // the taken one left it
  expect(cards[0]).toHaveTextContent(/^octo.*Traceback/);
  expect(cards[1]).toHaveTextContent(/^ada.*no new deps$/);
  expect(queued).not.toHaveTextContent("taken already");
  // its lines as written, a long one scrolling sideways, never broken mid-token; no reading cap on the card
  const text = cards[0]?.querySelector("[data-instruction-text]");
  expect(text?.textContent).toBe(trace);
  expect(text).toHaveClass("whitespace-pre", "overflow-x-auto");
  expect(text?.className).not.toMatch(/break-all|wrap-anywhere|break-words/);
  expect(cards[0]?.className).not.toMatch(/reading/);
});

test("a public view shows the run's actions and its gate's answer, each off with why", async () => {
  serve();
  const needs = {
    notification_id: 3,
    run_id: "r1",
    notification_type: "gate_waiting" as const,
    title: "gh:o/r#12 waits for you at gate needs_human-1",
    body: "Ship the plan?",
    task_key: "gh:o/r#12",
    link: null,
    gate_id: "needs_human-1",
    human_need: "instruction" as const,
  };
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json({ ...RUN, needs })),
  );
  renderWithRouter(asReader(<Harness />));

  await expectReadOnly(await screen.findByRole("button", { name: "Add instruction" }));
  // the header's Stop, then the card's beside Answer
  for (const stop of await screen.findAllByRole("button", { name: "Stop" })) {
    await expectReadOnly(stop);
  }
  await expectReadOnly(screen.getByRole("button", { name: "Answer" }));
  await expectReadOnly(screen.getByLabelText("Your answer"));
});
