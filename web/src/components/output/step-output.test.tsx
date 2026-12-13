import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { StepOutput } from "@/components/output/step-output";
import { STEP, line, showTranscript, tabNames } from "@/components/output/step-output.fixtures";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";
import events from "@/test/events.jsonl?raw";

test("tool calls between two messages fold into one line that opens on each call and its result", async () => {
  showTranscript();

  expect(await screen.findByText("I'll look at the widget code first.")).toBeInTheDocument();
  expect(screen.getByText("Make the widget return 1.")).toBeInTheDocument(); // the prompt
  expect(screen.queryByText("compacting the context")).not.toBeInTheDocument(); // progress is the log's
  const work = screen.getByRole("button", { name: "Worked 7s · ran 1 command · read 2 files" });
  expect(screen.queryByText("Bash: List the sources")).not.toBeInTheDocument();

  fireEvent.click(work);

  const calls = screen.getByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Bash: List the sources")).toBeInTheDocument();
  expect(within(calls).getByText("Read: /workspace/src/widget.py")).toBeInTheDocument();
  expect(within(calls).getByText(/assert widget\(\) == 1/)).toBeInTheDocument();
});

test("a subagent's messages show in its own pane under the call that started it, not in the main transcript", async () => {
  showTranscript();

  const main = await screen.findByRole("list", { name: "Transcript" });
  expect(screen.queryByText("Searching for callers of widget().")).not.toBeInTheDocument();
  // the Bash call beside the Agent one keeps its own row
  expect(
    within(main).getByRole("button", { name: "Worked 2s · ran 1 command · 1 failed" }),
  ).toBeInTheDocument();

  fireEvent.click(within(main).getByRole("button", { name: /Explore.*Find the widget's callers/ }));

  const pane = screen.getByRole("region", { name: "Subagent Explore" });
  expect(within(pane).getByText("Searching for callers of widget().")).toBeInTheDocument();
  expect(within(pane).getByText("Only the test calls it.")).toBeInTheDocument();
  expect(within(pane).getByText("Only src/test_widget.py calls widget().")).toBeInTheDocument(); // what it returned
  expect(within(main).queryByText("Only the test calls it.")).not.toBeInTheDocument();
});

test("a live transcript follows new events, its bar showing the usage they reported last", async () => {
  const stream = serveOutput(
    "transcript",
    [events.split("\n").slice(0, 5).join("\n") + "\n"],
    false,
  );
  server.use(stream.handler, serveOutput("log", [], false).handler);
  renderWithQuery(
    <StepOutput step={{ ...STEP, status: "running", outcome: null, outputs: null }} />,
  );

  expect(
    await screen.findByText(line("cost unknown · 12.8K tokens in · 40 out · 1 turns")),
  ).toBeInTheDocument();
  expect(tabNames()).toEqual(["Transcript", "Log"]); // no answer while it runs

  const send = await stream.live;
  send(
    [
      { event: "message", role: "assistant", text: "Still reading." },
      { event: "usage", usage: { tokens_in: 20000, tokens_out: 70, cost_usd: 0.1, turns: 2 } },
    ]
      .map((event) => JSON.stringify(event) + "\n")
      .join(""),
  );

  expect(await screen.findByText("Still reading.")).toBeInTheDocument();
  expect(screen.getByText(line("$0.10 · 20K tokens in · 70 out · 2 turns"))).toBeInTheDocument();
});

test("the transcript's Download menu offers fact's events and the raw transcript", async () => {
  showTranscript();

  const download = await screen.findByRole("button", { name: "Download" });
  expect(screen.queryByRole("menu", { name: "Download" })).not.toBeInTheDocument();
  fireEvent.click(download);

  const menu = screen.getByRole("menu", { name: "Download" });
  expect(within(menu).getByRole("menuitem", { name: "Transcript" })).toHaveAttribute(
    "href",
    "/api/v1/artifacts/runs/r1/implement/1/events.jsonl",
  );
  expect(within(menu).getByRole("menuitem", { name: "Raw transcript" })).toHaveAttribute(
    "href",
    "/api/v1/artifacts/runs/r1/implement/1/transcript.jsonl",
  );
});

test("the tabs run from the step's transcript to its output, the answer a card with its tokens and cost", async () => {
  showTranscript();

  await screen.findByText("I'll look at the widget code first.");
  expect(tabNames()).toEqual(["Transcript", "Log", "Output"]); // no inputs recorded, no edits
  expect(screen.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("region", { name: "Answer" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Output" }));
  const answer = screen.getByRole("region", { name: "Answer" });
  expect(answer).toHaveTextContent("done");
  expect(answer).toHaveTextContent("Made the widget return 1, covered by test_widget.");
  expect(within(answer).getByRole("listitem")).toHaveTextContent("The widget keeps its name.");
  // nothing recorded on the step: the usage its events reported last
  expect(answer).toHaveTextContent("$0.42 · 80K tokens in · 900 out · 6 turns · 22s");
});

test("a step that ended without an answer shows its outcome and its last message", async () => {
  const step = { ...STEP, outcome: "failed_error", outputs: {}, tokens_in: 5000, tokens_out: 50 };
  showTranscript({ step });

  fireEvent.click(await screen.findByRole("tab", { name: "Output" }));
  const answer = screen.getByRole("region", { name: "Answer" });
  expect(answer).toHaveTextContent("failed_error");
  expect(answer).toHaveTextContent("Done: the widget returns 1.");
  expect(answer).toHaveTextContent("cost unknown · 5K tokens in · 50 out · 22s"); // as the step recorded it
});

test("files edited lists each file with its lines, and a file opens its call in the transcript", async () => {
  showTranscript({ edits: true });

  fireEvent.click(await screen.findByRole("tab", { name: "Files edited" }));
  const files = screen.getByRole("list", { name: "Files edited" });
  const [widget, notes] = within(files).getAllByRole("button");
  // relative to the session's folder
  expect(widget).toHaveTextContent(/^src\/widget\.py1 edit\+2−1$/);
  expect(notes).toHaveTextContent(/^notes\.md1 failed0 edits\+0−0$/); // the failed write counts nowhere

  if (!widget) throw new Error("no file row");
  fireEvent.click(widget);

  expect(screen.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  const calls = await screen.findByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Edit src/widget.py")).toBeInTheDocument();
});
