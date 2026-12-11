import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { heldNeed } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A held task's card offers Plan beside Done: a person who would rather discuss the task than do what it asks plans it,
// and lands in its planning view (docs/spec/11-ui-and-notifications.md, Needs you card).

const KEY = "gh:Kahncode/fact#512";

test("Plan on a held task's card starts its planning and opens the planning view", async () => {
  const planned: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ params, response }) => {
      planned.push(params.key);
      return response(201).json({
        key: params.key,
        run: {
          run_id: "p1",
          project: "fact",
          temporal_url: "",
          workflow_id: "wf",
          workflow_type: "plan",
        },
      });
    }),
  );
  const { router } = renderWithRouter(<NeedsYou need={heldNeed(KEY)} project="fact" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  // no run: a person's action, Done once done; no run is open, so no Stop
  expect(card).toHaveTextContent(/^Needs human action\./);
  expect(within(card).getByLabelText("Instructions (optional)")).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Done" })).toBeEnabled();
  expect(within(card).queryByRole("button", { name: /Stop/ })).toBeNull();
  fireEvent.click(within(card).getByRole("button", { name: "Plan" }));

  await expect.poll(() => planned).toEqual([KEY]);
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/fact/tasks/${encodeURIComponent(KEY)}/plan`);
});

// A task its run held says why when the run's stage ended it (`RunDetail.end`): the stage by its label, out of attempts
// or timed out, and a link to that step on the run page; without one it reads as the notification says.

const HELD_NEED = {
  ...heldNeed(KEY),
  notification_id: 7,
  run_id: "r1",
  title: `${KEY} is held: its run needs you`,
  human_need: "instruction" as const,
};
const MANIFEST = [
  { id: "wait_for_ci", label: "Wait for CI", executor: "github" as const, loops_to: null },
];
const CI_STEPS = [1, 2, 3].map((attempt) =>
  step({
    id: `ci${String(attempt)}`,
    stage_id: "wait_for_ci",
    executor: "github",
    attempt,
    outcome: "failed_checks",
  }),
);

function heldRun(end: Schemas["RunEnd"] | null) {
  return runDetail({
    status: "finished",
    outcome: "needs_human",
    manifest: MANIFEST,
    steps: CI_STEPS,
    end,
  });
}

test("A held card names the stage that ended the run and its limit of attempts, and links to the step", async () => {
  const run = heldRun({ stage: "wait_for_ci", attempt: 3, limit: 2, cause: "out_of_attempts" });
  renderWithRouter(<NeedsYou need={HELD_NEED} project="fact" run={run} />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent(
    "Needs instruction. Wait for CI still not passing after 2 attempts.",
  );
  expect(within(card).getByText("Wait for CI").tagName).toBe("STRONG");
  expect(within(card).getByRole("link", { name: "Open the step" })).toHaveAttribute(
    "href",
    "/projects/fact/runs/r1?step=ci3",
  );
  // held by a run's end: Reschedule first, the last run to open, Plan; the run ended, so no Stop
  const actions = [...card.querySelectorAll("a, button")].map((each) => each.textContent);
  expect(actions).toEqual(["Reschedule", "Open the last run", "Open the step", "Plan"]);
  expect(within(card).queryByRole("button", { name: /Done|Stop/ })).toBeNull();
});

test("A held card says the stage timed out", async () => {
  const run = heldRun({ stage: "wait_for_ci", attempt: 1, limit: 2, cause: "timed_out" });
  renderWithRouter(<NeedsYou need={HELD_NEED} project="fact" run={run} />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent("Needs instruction. Wait for CI timed out.");
  expect(within(card).getByRole("link", { name: "Open the step" })).toHaveAttribute(
    "href",
    "/projects/fact/runs/r1?step=ci1",
  );
});

test("A held card whose run recorded no end reads as its notification says", async () => {
  renderWithRouter(<NeedsYou need={HELD_NEED} project="fact" run={heldRun(null)} />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent("Needs instruction. Its run needs you.");
  expect(within(card).queryByRole("link", { name: "Open the step" })).not.toBeInTheDocument();
  expect(within(card).getByRole("link", { name: "Open the last run" })).toBeInTheDocument();
});

// A hold no run made reads as its notification says: an untrusted issue's says who made it untrusted and how a
// maintainer releases it, never to do what the task says.

test("a run-less hold's card gives its notification's reason", async () => {
  const body =
    "fact will not run it: it was opened by @stranger, who is not a maintainer of this repository.";
  renderWithRouter(
    <NeedsYou need={{ ...heldNeed(KEY), notification_id: 9, body }} project="fact" />,
  );
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(within(card).getByText(body)).toBeInTheDocument();
  expect(within(card).queryByText(/Do what the task says/)).toBeNull();
});
