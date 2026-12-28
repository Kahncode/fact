import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { StepPage } from "@/components/run/step-page";
import { StepPanel } from "@/components/run/step-panel";
import { NARROW_QUERY } from "@/lib/narrow";
import { runDetail, step } from "@/test/fixtures";
import { renderWithQuery } from "@/test/render";
import { STANDARD, stepsOf } from "@/test/run-graph";

// The step panel's details: the harness and the model that ran, the one asked for beside it where they differ.

afterEach(() => {
  vi.unstubAllGlobals();
});

const NOW = new Date("2026-11-01T10:20:00Z");

function details(agent: ReturnType<typeof step>): string[] {
  renderWithQuery(
    <StepPanel
      run={runDetail({ steps: [agent] })}
      step={agent}
      now={NOW}
      onSelect={() => undefined}
      onClose={() => undefined}
    />,
  );
  return within(screen.getByLabelText("Status"))
    .getAllByRole("term")
    .map((term) => `${term.textContent}: ${term.nextElementSibling?.textContent ?? ""}`);
}

const ASKED = { harness: "claude-code", model: "opus", started_at: null, ended_at: null };

test("shows the harness CLI's version and the served model, the one asked for beside it", () => {
  const rows = details(
    step({ ...ASKED, harness_version: "2.1.331", served_model: "claude-opus-5-5" }),
  );
  expect(rows).toContain("Harness and model: claude-code · claude-opus-5-5");
  expect(rows).toContain("Model asked for: opus");
  expect(rows).toContain("Harness version: 2.1.331");
});

test("a step whose code names no model shows the one served", () => {
  const rows = details(
    step({ ...ASKED, harness: "codex", model: null, served_model: "gpt-6.2-sol" }),
  );
  expect(rows).toContain("Harness and model: codex · gpt-6.2-sol");
  expect(rows.some((row) => row.startsWith("Model asked for"))).toBe(false);
});

test("leaves out what the harness did not report", () => {
  const rows = details(step({ ...ASKED, harness_version: null, served_model: null }));
  expect(rows).toContain("Harness and model: claude-code · opus");
  expect(rows.some((row) => row.startsWith("Harness version"))).toBe(false);
  expect(rows.some((row) => row.startsWith("Model asked for"))).toBe(false);
});

test.each([StepPanel, StepPage])(
  "a step's checkpoints show with it, and what one warned of",
  (View) => {
    // the page is the narrow window's
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: View === StepPage && query === NARROW_QUERY,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    const steps = stepsOf("implement", "checkpoint", "lint", "checkpoint").map((one) =>
      one.id === "checkpoint-1" ? { ...one, outputs: { warning: "the push failed" } } : one,
    );
    const run = runDetail({ steps, manifest: STANDARD });
    const [implement, checkpoint] = steps;
    if (!implement || !checkpoint) throw new Error("no steps");
    const props = { run, now: NOW, onSelect: vi.fn(), onClose: () => undefined };

    const { unmount } = renderWithQuery(<View {...props} step={implement} />);
    expect(screen.getByRole("region", { name: "Checkpoint warnings" })).toHaveTextContent(
      "the push failed",
    );
    if (View === StepPage) fireEvent.click(screen.getByRole("button", { name: "Attempt 1 of 1" }));
    fireEvent.click(screen.getByText("Checkpoint 1"));
    expect(props.onSelect).toHaveBeenCalledWith(checkpoint); // not lint's, "Checkpoint 2"
    expect(screen.queryByText("Checkpoint 2")).toBeNull();
    unmount();

    renderWithQuery(<View {...props} step={checkpoint} />); // opened from its row: the same panel
    expect(screen.getByLabelText("Step Implement")).toHaveTextContent("Checkpoint 1");
  },
);
