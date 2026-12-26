import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { Harness, RUN, serve, step } from "@/routes/run.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("a step of a run whose files were deleted says so, keeps what its row holds and asks for no file", async () => {
  serve();
  const old = step({
    log_ref: "runs/r1/implement/1/output.log",
    transcript_ref: "runs/r1/implement/1/transcript.jsonl",
    changes_ref: "runs/r1/implement/1/changes.json",
    inputs: { model: "opus", prompt_artifact: "runs/r1/implement/1/prompt.md" },
    outputs: { summary: "Made the widget return 1." },
  });
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) =>
      response(200).json({
        ...RUN,
        status: "finished",
        outcome: "succeeded",
        ended_at: "2026-11-01T10:10:00Z",
        files_deleted_at: "2026-12-02T10:00:00Z",
        steps: [old],
      }),
    ),
  );
  const asked: string[] = [];
  server.events.on("request:start", ({ request }) => {
    asked.push(new URL(request.url).pathname);
  });
  renderWithRouter(<Harness />);

  const steps = await screen.findByRole("table", { name: "Steps" });
  fireEvent.click(within(steps).getByText("Passed"));

  const panel = screen.getByRole("complementary", { name: "Step Implement" });
  expect(within(panel).getByText("Files deleted")).toBeInTheDocument();
  const tabs = within(panel).getByRole("tablist", { name: "Output" });
  expect(
    within(tabs)
      .getAllByRole("tab")
      .map((tab) => tab.textContent),
  ).toEqual(["Inputs", "Transcript", "Output"]);
  fireEvent.click(within(tabs).getByRole("tab", { name: "Output" }));
  expect(within(panel).getByText("Made the widget return 1.")).toBeInTheDocument();
  expect(asked.filter((path) => /artifacts|\/output\//.test(path))).toEqual([]);
});
