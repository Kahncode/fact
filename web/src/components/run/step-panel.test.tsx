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

test("a step on a provider shows it with the model, and lists each model that answered", () => {
  const answered = { cache_read_tokens: 0, cache_write_tokens: 0 };
  const rows = details(
    step({
      ...{ ...ASKED, harness: "pi", model: "openrouter/auto-code", provider: "openrouter" },
      served_model: "z-ai/glm-5.4",
      served_models: [
        {
          model: "z-ai/glm-5.4",
          calls: 12,
          tokens_in: 800,
          tokens_out: 90,
          cost_usd: 0.4,
          ...answered,
        },
        {
          model: "acme/small",
          calls: 1,
          tokens_in: 70,
          tokens_out: 5,
          cost_usd: null,
          ...answered,
        },
      ],
    }),
  );
  expect(rows).toContain("Harness and model: pi · openrouter · z-ai/glm-5.4and 1 other model");
  const models = screen.getByRole("region", { name: "Models that answered", hidden: true });
  expect(models).toHaveTextContent("z-ai/glm-5.412 calls · 800 in · 90 out · $0.40");
  expect(models).toHaveTextContent("acme/small1 call · 70 in · 5 out · unknown");
});

test("a script that called a model shows it without a harness, and an unknown cost as such", () => {
  const script = {
    harness: null,
    model: null,
    served_model: "acme/judge",
    cost_usd: null,
  } as const;
  const rows = details(step({ ...script, executor: "shell", started_at: null, ended_at: null }));
  expect(rows).toContain("Model: acme/judge");
  expect(rows.some((row) => row.startsWith("Harness"))).toBe(false);
  expect(screen.getByLabelText("Cost")).toHaveTextContent("Costunknown");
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

test.each([
  ["panel", StepPanel],
  ["narrow window's page", StepPage],
])("the %s says what the step does, a checkpoint's what the step before it does", (_, View) => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === NARROW_QUERY && View === StepPage,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  const steps = stepsOf("implement", "checkpoint!", "review");
  const manifest = STANDARD.map((stage) =>
    stage.id === "implement" ? { ...stage, description: "Writes the change." } : stage,
  );
  const run = runDetail({ steps, manifest });
  const show = (stage: string) => {
    const shown = steps.find((each) => each.stage_id === stage);
    if (!shown) throw new Error(`no step of ${stage}`);
    return renderWithQuery(
      <View
        run={run}
        step={shown}
        now={NOW}
        onSelect={() => undefined}
        onClose={() => undefined}
      />,
    );
  };

  for (const stage of ["implement", "checkpoint"]) {
    const { unmount } = show(stage);
    expect(screen.getByText("Writes the change.")).toBeInTheDocument();
    unmount();
  }
  show("review");
  expect(screen.queryByText("Writes the change.")).toBeNull();
});
