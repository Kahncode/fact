import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { heldNeed } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { runDetail, step } from "@/test/fixtures";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";

// The held card of a failed run says what it failed on, a scoring run's too, which leaves no handoff note
// (docs/spec/ui-inbox.md, A held task).

const NEED = {
  ...heldNeed("gh:Kahncode/fact#512"),
  notification_id: 7,
  run_id: "r1",
  held_reason: "the last 3 runs failed in a row",
  human_need: "instruction" as const,
};
const ERROR = "RuntimeError: docker: no such image";
const STEPS = [
  step({ id: "s1", stage_id: "prepare", outcome: "failed_error", outputs: { error: ERROR } }),
  step({ id: "s2", stage_id: "teardown", outcome: "passed" }),
];

test.each([null, "Check the branch before building on it."])(
  "A failed run's card shows its last failed step's error, with the note %s left out",
  async (note) => {
    const run = runDetail({
      status: "finished",
      outcome: "failed",
      steps: STEPS,
      handoff_note: note,
    });
    renderWithRouter(<NeedsYou need={NEED} project="fact" run={run} />);
    const card = await screen.findByRole("region", { name: "Needs you" });

    expect(card).toHaveTextContent("The last 3 runs failed in a row.");
    expect(within(card).getByText(ERROR)).toBeInTheDocument();
    expect(within(card).queryByText(/Check the branch/)).toBeNull();
    expect((await openMore(card)).getByRole("link", { name: "Open the step" })).toHaveAttribute(
      "href",
      "/projects/fact/runs/r1?step=s1",
    );
  },
);

test("A stopped run's card keeps its handoff note", async () => {
  const run = runDetail({
    status: "finished",
    outcome: "stopped",
    steps: STEPS,
    handoff_note: "Stopped by a person.",
  });
  renderWithRouter(<NeedsYou need={NEED} project="fact" run={run} />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(within(card).getByText("Stopped by a person.")).toBeInTheDocument();
  expect(within(card).queryByText(ERROR)).toBeNull();
});
