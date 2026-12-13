import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { StepTimings } from "@/components/run/step-timings";
import { step } from "@/test/fixtures";

// An interactive turn's agent step, its phase timings recorded in `outputs.timings`.

const WARM = step({
  stage_id: "plan",
  outputs: {
    summary: "turn",
    timings: {
      start_type: "warm",
      agent_start_ms: 420,
      first_token_ms: 1250,
      model_ms: 4000,
      checkpoint_ms: 800,
      total_ms: 6900,
    },
  },
});

function rows(list: HTMLElement): string[] {
  return within(list)
    .getAllByRole("term")
    .map((term) => `${term.textContent}: ${term.nextElementSibling?.textContent ?? ""}`);
}

test("shows how the turn started and each phase that applied, in the order the turn ran them", () => {
  render(<StepTimings step={WARM} />);

  expect(rows(screen.getByLabelText("Turn timings"))).toEqual([
    "Start: Warm",
    "Agent start: 0.4s",
    "Request to first token: 1.3s",
    "Model: 4.0s",
    "Checkpoint: 0.8s",
    "Total: 6.9s",
  ]);
});

test("shows a cold resume's workspace, container and restored session", () => {
  const cold = step({
    outputs: {
      timings: {
        start_type: "cold_resume",
        slot_wait_ms: 2000,
        workspace_ms: 3100,
        container_start_ms: 900,
        restore_ms: 240,
        total_ms: 72_000,
      },
    },
  });
  render(<StepTimings step={cold} />);

  expect(rows(screen.getByLabelText("Turn timings"))).toEqual([
    "Start: Cold resume",
    "Slot wait: 2.0s",
    "Workspace: 3.1s",
    "Container start: 0.9s",
    "Session restore: 0.2s",
    "Total: 1m 12s",
  ]);
});

test("shows nothing for a step that recorded no timings", () => {
  render(<StepTimings step={step({ outputs: { summary: "done" } })} />);

  expect(screen.queryByLabelText("Turn timings")).not.toBeInTheDocument();
});
