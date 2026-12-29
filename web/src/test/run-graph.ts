import type { Schemas } from "@/api/client";
import { step } from "@/test/fixtures";

// The run graph's fixtures: the Standard workflow's manifest, and a run's steps from the stages it ran.

type Stage = Schemas["ManifestStage"];

const main = (id: string, label: string, more: Partial<Stage> = {}): Stage => ({
  id,
  label,
  executor: "agent",
  place: "main_path",
  hidden_until_started: false,
  ...more,
});
const off = (id: string, label: string, leaves: string, more: Partial<Stage> = {}): Stage =>
  main(id, label, { place: "alternative_path", leaves_from: leaves, ...more });

export const STANDARD: Stage[] = [
  main("prepare", "Prepare workspace"),
  main("setup", "Set up workspace"),
  main("checkpoint", "Checkpoint", { place: "folded" }),
  main("implement", "Implement"),
  main("lint", "Lint", { loops_to: "implement" }),
  main("test", "Test", { loops_to: "implement" }),
  off("fact_check", "Check .fact/", "test", { loops_to: "implement", hidden_until_started: true }),
  main("review", "Review"),
  off("address", "Address review", "review", { loops_to: "lint", returns_to: "lint" }),
  main("learn", "Learn"),
  main("push", "Push", { place: "folded" }),
  main("open_pr", "Open PR"),
  main("wait_for_ci", "Wait for CI", { loops_to: "fix_ci" }),
  off("fix_ci", "Fix CI", "wait_for_ci", { loops_to: "open_pr", returns_to: "open_pr" }),
  off("rerun_ci", "Re-run CI", "wait_for_ci", { returns_to: "wait_for_ci" }),
  main("classify", "Classify"),
  main("label_prs", "Label PRs"),
  main("wait_for_review", "Wait for review", { executor: "gate" }),
  off("review_reply", "Reply to review", "wait_for_review", { loops_to: "implement" }),
  main("merge", "Merge"),
  off("sync_base", "Merge base branch", "merge", { returns_to: "wait_for_ci" }),
  off("resolve_conflicts", "Resolve conflicts", "merge", {
    loops_to: "sync_base",
    returns_to: "wait_for_ci",
  }),
  main("needs_human", "Ask Human", { executor: "gate", place: "any_agent_step" }),
  main("answer", "Read the answer", { place: "any_agent_step" }),
  main("follow_ups", "File follow-ups"),
];

/** A finished step per stage named, a minute apart, in the order given; one ending in `!` failed. */
export function stepsOf(...stages: string[]): Schemas["StepOut"][] {
  const attempts = new Map<string, number>();
  return stages.map((name, at) => {
    const stage = name.replace("!", "");
    const attempt = (attempts.get(stage) ?? 0) + 1;
    attempts.set(stage, attempt);
    const minute = (offset: number) =>
      new Date(Date.UTC(2026, 10, 1, 10, 2 * at + offset)).toISOString();
    return step({
      id: `${stage}-${String(attempt)}`,
      stage_id: stage,
      attempt,
      outcome: name.endsWith("!") ? "failed_checks" : "passed",
      started_at: minute(0),
      ended_at: minute(1),
    });
  });
}
