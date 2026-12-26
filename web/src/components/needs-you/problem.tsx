import { CodeSpans } from "@/components/code-spans";
import { PlanRedBranch } from "@/components/home/plan-red-branch";
import { LiftBudget, Resume, ToSettings, type Paused } from "@/components/home/problem-actions";
import { NeedsYouCard } from "@/components/needs-you/card";
import { FixWithAi } from "@/components/needs-you/fix-with-ai";
import type { Need } from "@/components/needs-you/need";
import { useAllowed } from "@/lib/access";

// The Inbox card of a project problem the API keeps or a project's runner sent (docs/spec/project-problems.md,
// Project problems): what it stops, and for an admin the banner's action. It leaves the inbox once its cause passes.

const RUNNER_FIXES: Record<string, (machine: string) => string> = {
  docker: (machine) => `start Docker on ${machine}`,
  git: (machine) => `check that ${machine} reaches GitHub (its network, its git)`,
  filesystem: (machine) => `free disk space or fix the file system on ${machine}`,
};

/** `pool_paused:<project>:<pool key>:<case>`: the pool and how it was paused. */
function pauseOf(key: string): { pool: string; paused: Paused } {
  const [, , pool = "", paused] = key.split(":");
  const known = paused === "pool_reserve" || paused === "pool_misconfigured";
  return { pool, paused: known ? paused : "pool_paused" };
}

/** What to do about a paused pool; `inCode`: an error of a workflow's code paused it, not a machine. */
function pauseReason(paused: Paused, inCode: boolean): string {
  if (paused !== "pool_misconfigured")
    return "The runner pool is paused. No new task starts until it is resumed.";
  return inCode
    ? "Fix the workflow's code, then resume the pool. The task then starts again in a new run."
    : "Fix the machine as the error says, then resume the pool. Its runs wait and go on from there.";
}

export function ProblemCard({ need, project }: { need: Need; project: string }) {
  const { admin } = useAllowed();
  const key = need.dedupe_key ?? "";
  switch (need.notification_type) {
    case "no_runner":
      return (
        <NeedsYouCard reason="Connect a runner: nothing in this project runs until a machine joins its pool.">
          {admin && <ToSettings project={project}>Connect a runner</ToSettings>}
        </NeedsYouCard>
      );
    case "runner_problem": {
      const machine = need.refusal?.machine_id ?? "the runner";
      const cause = key.split(":").at(-1) ?? "";
      const fix =
        RUNNER_FIXES[cause]?.(`\`${machine}\``) ?? `fix what the error says on \`${machine}\``;
      return (
        <NeedsYouCard
          reason={
            <CodeSpans
              text={`${fix.charAt(0).toUpperCase()}${fix.slice(1)}. The fix is on that machine.`}
            />
          }
        >
          {admin && <ToSettings project={project}>Open Runners</ToSettings>}
        </NeedsYouCard>
      );
    }
    case "pool_paused": {
      const { pool, paused } = pauseOf(key);
      return (
        <NeedsYouCard reason={pauseReason(paused, Boolean(need.refusal))}>
          {admin && need.refusal && (
            <FixWithAi
              project={project}
              fix={{ refusal: need.refusal, error: need.body, raised: true }}
            />
          )}
          {admin && <Resume project={project} paused={paused} pool={pool} />}
        </NeedsYouCard>
      );
    }
    case "project_paused":
      return (
        <NeedsYouCard reason="The project is paused: no new task starts until it is resumed.">
          {admin && <Resume project={project} paused="project_paused" />}
        </NeedsYouCard>
      );
    case "budget_reached":
      return (
        <NeedsYouCard reason="The project spent its daily budget: nothing of it runs until 00:00 UTC, unless an admin lifts it for today.">
          {admin && <LiftBudget project={project} />}
        </NeedsYouCard>
      );
    case "default_branch_red":
      // informational: it leaves the inbox once the branch is green again, whoever fixes it
      return (
        <NeedsYouCard reason="The default branch is red.">
          <PlanRedBranch project={project} title={need.title} detail={need.body} />
        </NeedsYouCard>
      );
    default:
      return null;
  }
}
