import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { TranscriptView } from "@/components/output/transcript-view";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";
import transcript from "@/test/transcript.jsonl?raw";

// A recorded `stream-json` transcript: the agent reads code, then asks a `reviewer` subagent, which asks an
// `Explore` subagent of its own, then answers with a structured output.

function showTranscript() {
  const middle = transcript.indexOf("toolu_rev"); // a chunk ending inside a line
  server.use(
    serveOutput("transcript", [transcript.slice(0, middle), transcript.slice(middle)]).handler,
  );
  render(<TranscriptView stepId="s1" live={false} download="/api/v1/artifacts/x" />);
}

test("tool calls between two messages fold into one line that opens on each call and its result", async () => {
  showTranscript();

  expect(await screen.findByText("I'll look at the widget code first.")).toBeInTheDocument();
  const work = screen.getByRole("button", { name: "Worked 7s · ran 1 command · read 2 files" });
  expect(screen.queryByText("Bash: List the sources")).not.toBeInTheDocument();

  fireEvent.click(work);

  const calls = screen.getByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Bash: List the sources")).toBeInTheDocument();
  expect(within(calls).getByText("Read: /workspace/src/widget.py")).toBeInTheDocument();
  expect(within(calls).getByText(/assert widget\(\) == 1/)).toBeInTheDocument(); // a result in text blocks
});

test("a subagent opens its transcript beside its parent's, and a breadcrumb walks back up", async () => {
  showTranscript();

  const reviewer = await screen.findByRole("button", {
    name: /reviewer.*Review the widget change.*done.*10s/,
  });
  expect(screen.queryByText("Checking which tests cover the widget.")).not.toBeInTheDocument();

  fireEvent.click(reviewer);
  const pane = screen.getByRole("region", { name: "Subagent reviewer" });
  expect(within(pane).getByText("Checking which tests cover the widget.")).toBeInTheDocument();
  expect(within(pane).getByRole("region", { name: "Returned" })).toHaveTextContent("Looks good.");

  fireEvent.click(within(pane).getByRole("button", { name: /Explore.*Find the widget's tests/ }));

  const deeper = screen.getByRole("region", { name: "Subagent Explore" });
  expect(within(deeper).getByRole("navigation", { name: "Subagents" })).toHaveTextContent(
    "Main›reviewer›Explore",
  );
  expect(
    within(deeper).getByRole("button", { name: "Worked 1s · ran 1 file search" }),
  ).toBeInTheDocument();
  expect(within(deeper).getByRole("region", { name: "Returned" })).toHaveTextContent(
    "One test file calls widget(): src/test_widget.py.",
  );
  // its parent's transcript is the one beside it now
  expect(screen.getByRole("list", { name: "Transcript of reviewer" })).toBeInTheDocument();

  fireEvent.click(within(deeper).getByRole("button", { name: "Main" }));
  expect(screen.queryByRole("region", { name: /^Subagent/ })).not.toBeInTheDocument();
  expect(screen.getByRole("list", { name: "Transcript" })).toBeInTheDocument();
});

test("the final structured answer is a card with its tokens and cost", async () => {
  showTranscript();

  const answer = await screen.findByRole("region", { name: "Answer" });
  expect(answer).toHaveTextContent("done");
  expect(answer).toHaveTextContent("Made the widget return 1, covered by test_widget.");
  expect(within(answer).getByRole("listitem")).toHaveTextContent("The widget keeps its name.");
  expect(answer).toHaveTextContent("$0.42 · 80,000 tokens in · 900 out · 6 turns · 22s");
});
