import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { LogView } from "@/components/output/log-view";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";

test("a live log shows its colors and line numbers, finds a line, and takes appended lines", async () => {
  const stream = serveOutput("log", ["$ pytest\n\x1b[31mFAILED\x1b[0m test_widget\n"], false);
  server.use(stream.handler);

  render(
    <LogView
      step={{ run_id: "r1", stage_id: "checks", attempt: 1 }}
      live
      download="/api/v1/artifacts/runs/r1/checks/1/output.log"
    />,
  );

  const failed = await screen.findByText("FAILED");
  expect(failed.style.getPropertyValue("color")).toBe("var(--ansi-1)");
  expect(screen.getAllByRole("listitem")[1]).toHaveTextContent(/^2FAILED test_widget$/);
  expect(screen.getByRole("button", { name: "Follow" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("link", { name: "Download" })).toHaveAttribute(
    "href",
    "/api/v1/artifacts/runs/r1/checks/1/output.log",
  );

  fireEvent.change(screen.getByRole("searchbox", { name: "Search the log" }), {
    target: { value: "widget" },
  });
  expect(screen.getByText("1 of 1")).toBeInTheDocument();
  expect(screen.getByText("widget", { selector: "mark" })).toBeInTheDocument();

  (await stream.live)("1 failed in 0.2s\n");
  expect(await screen.findByText("1 failed in 0.2s")).toBeInTheDocument();
});
