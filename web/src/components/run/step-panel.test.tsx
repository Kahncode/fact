import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { StepPanel } from "@/components/run/step-panel";
import { runDetail, step } from "@/test/fixtures";
import { renderWithQuery } from "@/test/render";

// The step panel's details: the harness and model asked for, and beside them what ran, as the harness reported it.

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

test("shows the harness CLI's version and the served model beside what was asked", () => {
  const rows = details(
    step({ ...ASKED, harness_version: "2.1.331", served_model: "claude-opus-5-5" }),
  );
  expect(rows).toContain("Harness and model: claude-code · opus");
  expect(rows).toContain("Harness version: 2.1.331");
  expect(rows).toContain("Served model: claude-opus-5-5");
});

test("leaves out what the harness did not report", () => {
  const rows = details(step({ ...ASKED, harness_version: null, served_model: null }));
  expect(rows).toContain("Harness and model: claude-code · opus");
  expect(rows.some((row) => row.startsWith("Harness version"))).toBe(false);
  expect(rows.some((row) => row.startsWith("Served model"))).toBe(false);
});
