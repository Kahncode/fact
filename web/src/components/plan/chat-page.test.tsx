import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { openInList, row } from "@/components/chats/chats-view.fixtures";
import { COMPLETE, output, PROPOSAL, RUN, tooltipOf } from "@/routes/plan.fixtures";
import { runDetail, step } from "@/test/fixtures";

// What a chat holds decides what its page shows and commits (docs/spec/ui-chats.md, What the commit button says, Once
// the PR is open): a plan, a `.fact/` change, or both.

const FACT = {
  repo: "acme/app",
  path: ".fact/checks.yaml",
  status: "A",
  diff: "@@ -0,0 +1 @@\n+a",
};
const SPEC = { ...FACT, path: "spec/csv.md" };
const FACT_PR = { title: "chore(fact): check the CSV", body: "One more check." };
const TASK = { ref: "a", title: "feat(api): the CSV route" };
const BOTH = {
  ...PROPOSAL,
  create: ["a", "b", "c"].map((ref) => ({ ...TASK, ref })),
  fact_pr: FACT_PR,
};
const FACT_ALONE = { create: [], edit: [], close: [], fact_pr: FACT_PR };

/** The chat's run once its last turn saved `files`. */
function runWith(files: (typeof FACT)[], more: Partial<Schemas["RunDetail"]> = {}) {
  const saved = step({ stage_id: "checkpoint", executor: "shell", status: "finished" });
  return runDetail({
    ...RUN,
    steps: [{ ...saved, outputs: { pushed: {}, changes: files } }],
    ...more,
  });
}

test("a plan with a .fact/ change has a tab for each, and one click commits both", async () => {
  const { calls } = openInList({ ...COMPLETE, output: BOTH }, runWith([SPEC, FACT]), "your_turn");

  const tabs = within(await screen.findByRole("group", { name: "Plan" }));
  expect(tabs.getAllByRole("button").map((tab) => tab.textContent)).toEqual([
    "Spec 1",
    "Tasks 3",
    ".fact/ 1",
  ]);
  fireEvent.click(tabs.getByRole("button", { name: ".fact/ 1" }));
  expect(screen.getByRole("list", { name: ".fact/ changes" })).toHaveTextContent(FACT.path);
  fireEvent.click(screen.getByRole("button", { name: "Commit 3 tasks + PR" }));

  await expect.poll(() => calls).toEqual(["commit"]);
});

test("a .fact/ change alone offers Open PR, off with why while its check fails", async () => {
  const failing = { ...COMPLETE, can_commit: false, check_passed: false, output: FACT_ALONE };
  openInList(failing, runWith([FACT]), "your_turn");

  expect(await screen.findByRole("region", { name: "Changes" })).toHaveTextContent(FACT.path);
  const open = screen.getByRole("button", { name: "Open PR" });
  expect(open).toBeDisabled();
  expect(await tooltipOf(open)).toBe(".fact/ does not pass the checks yet");
});

test("committed with its PR, the chat is in review in its header and its row, and ends with the PR", async () => {
  const pr = { repo: "acme/app", number: 7, url: "https://github.com/acme/app/pull/7" };
  const run = runWith([SPEC, FACT], {
    status: "finished",
    outcome: "succeeded",
    outputs: [output("proposal", BOTH), output("tasks", { created: { a: "gh:acme/app#8" } })],
    prs: [{ ...pr, state: "open", merge_review: null }],
  });
  openInList(COMPLETE, run, "ready_to_commit");

  const card = await screen.findByRole("listitem", { name: "PR #7" });
  expect(card).toHaveTextContent(FACT_PR.title);
  expect(within(card).getByRole("link", { name: "Review PR" })).toHaveAttribute("href", pr.url);
  expect(screen.getByText("In review", { selector: "[role=status] *" })).toBeInTheDocument();
  await expect.poll(async () => (await row()).textContent).toContain("In review");
  expect(screen.getByPlaceholderText("Ask for a change to this PR…")).toBeEnabled();
});

test("a plan written whose PR failed says both, and the PR alone is tried again", async () => {
  const action: Schemas["ActionProgress"] = {
    label: "Commit plan",
    started_at: "2026-11-29T08:10:00Z",
    ended_at: "2026-11-29T08:12:00Z",
    prs: [],
    steps: [
      { step_id: "tasks", label: "Write the tasks", state: "passed", result: "wrote 3 tasks" },
      { step_id: "fact_pr", label: "Open the .fact/ PR", state: "failed", error: "GitHub is down" },
    ],
  };
  const { calls } = openInList(
    { ...COMPLETE, can_commit: false, output: FACT_ALONE, commit_error: "GitHub is down", action },
    runWith([SPEC, FACT], { outputs: [output("tasks", { created: { a: "gh:acme/app#8" } })] }),
    "your_turn",
  );

  const failed = await screen.findByRole("listitem", { name: "The PR was not opened" });
  expect(failed).toHaveTextContent("Wrote 3 tasks");
  expect(failed).toHaveTextContent("GitHub is down");
  fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));

  await expect.poll(() => calls).toEqual(["commit"]);
});
