import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { STEP, showTranscript, tabNames } from "@/components/output/step-output.fixtures";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { http, server } from "@/test/server";
import events from "@/test/events.jsonl?raw";

test("an agent step's prompt has its own tab, as the agent got it; Inputs holds the recorded values", async () => {
  const inputs = {
    harness: "claude-code",
    prompt: "implement",
    context: { task_title: "Add a widget" },
    prompt_artifact: "runs/r1/implement/1/the-prompt.md",
  };
  server.use(
    serveOutput("transcript", []).handler,
    serveOutput("log", []).handler,
    http.untyped.get("/api/v1/artifacts/runs/r1/implement/1/the-prompt.md", () =>
      HttpResponse.text(["<task>", "Add a widget", "</task>"].join("\n")),
    ),
  );
  renderWithQuery(<StepOutput step={{ ...STEP, inputs }} />);

  fireEvent.click(await screen.findByRole("tab", { name: "Prompt" }));
  // as sent: tags kept, not rendered away
  expect(screen.getByRole("tabpanel", { name: "Prompt" })).toHaveTextContent(
    "<task> Add a widget </task>",
  );

  fireEvent.click(screen.getByRole("tab", { name: "Inputs" }));
  const fields = screen.getByRole("region", { name: "Input fields" });
  expect(within(fields).getByText("claude-code")).toBeInTheDocument();
  expect(within(fields).getByText("Add a widget")).toBeInTheDocument(); // a nested value, as a field of its own
  expect(within(fields).queryByText("prompt_artifact")).not.toBeInTheDocument();

  fireEvent.click(within(fields).getByRole("button", { name: "JSON" }));
  expect(within(fields).getByText(/"task_title": "Add a widget"/)).toBeInTheDocument();
});

test("an Instructions tab after Inputs lists what the step's session received, oldest first", async () => {
  const log =
    "E   at /workspace/src/a/very/long/path/that/must/not/break/widget.py:12 in render_widget";
  const instructions: Schemas["StepInstruction"][] = [
    {
      author: "ada",
      at: "2026-11-29T09:00:00Z",
      source: "next_run",
      delivery: "context",
      text: "I rotated the key.",
    },
    {
      author: "octo",
      at: "2026-11-29T10:00:10Z",
      source: "add_instruction",
      delivery: "running_session",
      text: `The test fails with:\n${log}`,
    },
  ];
  const inputs = { harness: "claude-code", prompt: "implement" };
  showTranscript({ step: { ...STEP, inputs, instructions } });

  await screen.findByText("I'll look at the widget code first.");
  expect(tabNames()).toEqual(["Inputs", "Instructions", "Transcript", "Log", "Output"]);
  fireEvent.click(screen.getByRole("tab", { name: "Instructions" }));
  const items = within(screen.getByRole("list", { name: "Instructions received" })).getAllByRole(
    "listitem",
  );
  expect(items).toHaveLength(2);
  expect(items[0]).toHaveTextContent(
    /^ada.*Instructions for the next run.*In its context at the start.*I rotated the key\.$/,
  );
  expect(items[1]).toHaveTextContent(/^octo.*Add instruction.*Sent while it ran/);
  // the text as the session got it: its lines kept, a long one scrolling sideways, never broken mid-token
  const text = items[1]?.querySelector("[data-instruction-text]");
  expect(text?.textContent).toBe(`The test fails with:\n${log}`);
  expect(text).toHaveClass("whitespace-pre", "overflow-x-auto");
  expect(text?.className).not.toMatch(/break-all|wrap-anywhere|break-words/);
});

test("a step without instructions has no Instructions tab", async () => {
  showTranscript({ step: { ...STEP, instructions: null } });

  await screen.findByText("I'll look at the widget code first.");
  expect(tabNames()).not.toContain("Instructions");
});

test("a running step lists an instruction it took before its row records it", async () => {
  const step = { ...STEP, status: "running" as const, ended_at: null, instructions: null };
  server.use(serveOutput("transcript", [events]).handler, serveOutput("log", []).handler);
  const steering: Schemas["SteeringStatus"][] = [
    {
      id: "i1",
      text: "use the fixture",
      author: "octo",
      at: "2026-11-29T10:00:10Z",
      state: "delivered",
      delivery: "running_session",
      stage_id: "implement",
      attempt: 1,
    },
    { id: "i2", text: "still queued", author: "octo", at: "2026-11-29T10:00:20Z", state: "queued" },
  ];
  renderWithQuery(<StepOutput step={step} steering={steering} />);

  fireEvent.click(await screen.findByRole("tab", { name: "Instructions" }));
  const items = within(screen.getByRole("list", { name: "Instructions received" })).getAllByRole(
    "listitem",
  );
  expect(items.map((item) => item.querySelector("[data-instruction-text]")?.textContent)).toEqual([
    "use the fixture",
  ]);
});

test("a later attempt of the stage does not list what an earlier attempt took", async () => {
  const step = {
    ...STEP,
    attempt: 2,
    status: "running" as const,
    ended_at: null,
    instructions: null,
  };
  server.use(serveOutput("transcript", [events]).handler, serveOutput("log", []).handler);
  const taken = (id: string, text: string, attempt: number): Schemas["SteeringStatus"] => ({
    id,
    text,
    author: "octo",
    at: "2026-11-29T10:00:10Z",
    state: "delivered",
    delivery: "running_session",
    stage_id: "implement",
    attempt,
  });
  const steering = [taken("i1", "taken by attempt 1", 1), taken("i2", "taken by attempt 2", 2)];
  renderWithQuery(<StepOutput step={step} steering={steering} />);

  fireEvent.click(await screen.findByRole("tab", { name: "Instructions" }));
  const items = within(screen.getByRole("list", { name: "Instructions received" })).getAllByRole(
    "listitem",
  );
  expect(items.map((item) => item.querySelector("[data-instruction-text]")?.textContent)).toEqual([
    "taken by attempt 2",
  ]);
});
