import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { StepOutput } from "@/components/output/step-output";
import { STEP } from "@/components/output/step-output.fixtures";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";

// What happened to the session, not in its conversation: a row per notice, between the work rows, in its own agent's
// transcript.

const EVENTS = [
  { event: "message", role: "assistant", text: "Looking at the widget." },
  { event: "tool_call", id: "call_r1", name: "Read", input: { file_path: "/workspace/a.py" } },
  { event: "notice", notice_type: "compaction", text: "Context compacted · 182K → 41K tokens" },
  { event: "tool_call", id: "call_r2", name: "Read", input: { file_path: "/workspace/b.py" } },
  {
    event: "notice",
    notice_type: "api_retry",
    severity: "warning",
    text: "Rate limited · retrying in 30 s (attempt 2 of 10)",
  },
  {
    event: "notice",
    notice_type: "background_task",
    text: "Background task started: pnpm e2e (task 4)",
  },
  {
    event: "notice",
    notice_type: "rate_limit",
    severity: "error",
    text: "Usage limit reached (five-hour) · resets 2026-12-13 15:00 UTC",
  },
  {
    event: "notice",
    notice_type: "unknown",
    text: "Not understood yet: system/vcs_state_changed",
    native_type: "system/vcs_state_changed",
  },
  { event: "tool_call", id: "call_agent", name: "Agent", input: { subagent_type: "Explore" } },
  { event: "message", role: "assistant", text: "Searching.", parent_id: "call_agent" },
  {
    event: "notice",
    notice_type: "api_retry",
    severity: "warning",
    text: "API request failed (overloaded, 529) · retrying in 1 s (attempt 1 of 10)",
    parent_id: "call_agent",
  },
]
  .map((event) => JSON.stringify(event) + "\n")
  .join("");

function notice(text: string): HTMLElement {
  const row = screen.getByText(text).closest<HTMLElement>("[data-notice-type]");
  if (!row) throw new Error(`no notice row for ${text}`);
  return row;
}

test("each notice is a row of its type and severity, a subagent's in its own pane", async () => {
  server.use(serveOutput("transcript", [EVENTS]).handler, serveOutput("log", []).handler);
  renderWithQuery(<StepOutput step={STEP} />);

  const main = await screen.findByRole("list", { name: "Transcript" });
  expect(within(main).getByText("Context compacted · 182K → 41K tokens")).toBeInTheDocument();
  // the compaction splits the tool activity around it
  expect(within(main).getAllByRole("button", { name: /read 1 file$/ })).toHaveLength(2);
  const rows = [
    ["Context compacted · 182K → 41K tokens", "compaction", "info"],
    ["Rate limited · retrying in 30 s (attempt 2 of 10)", "api_retry", "warning"],
    ["Background task started: pnpm e2e (task 4)", "background_task", "info"],
    ["Usage limit reached (five-hour) · resets 2026-12-13 15:00 UTC", "rate_limit", "error"],
    ["Not understood yet: system/vcs_state_changed", "unknown", "info"],
  ];
  for (const [text, noticeType, severity] of rows) {
    const row = notice(text ?? "");
    expect(row).toHaveAttribute("data-notice-type", noticeType);
    expect(row).toHaveAttribute("data-severity", severity);
  }
  expect(notice(rows[3]?.[0] ?? "")).toHaveClass("text-status-failed");
  expect(notice(rows[1]?.[0] ?? "")).toHaveClass("bg-status-waiting/15");
  expect(notice(rows[4]?.[0] ?? "")).toHaveClass("border-dashed");
  const retried = "API request failed (overloaded, 529) · retrying in 1 s (attempt 1 of 10)";
  expect(within(main).queryByText(retried)).not.toBeInTheDocument();

  fireEvent.click(within(main).getByRole("button", { name: /Explore/ }));

  const pane = screen.getByRole("region", { name: "Subagent Explore" });
  expect(within(pane).getByText(retried)).toBeInTheDocument();
});
