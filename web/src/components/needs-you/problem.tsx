import { useNavigate } from "@tanstack/react-router";

import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { CodeSpans } from "@/components/home/banners";
import { LiftBudget, Resume, ToSettings, type Paused } from "@/components/home/problem-actions";
import { NeedsYouCard } from "@/components/needs-you/card";
import { FixWithAi } from "@/components/needs-you/fix-with-ai";
import type { Need } from "@/components/needs-you/need";
import { useAllowed } from "@/lib/access";
import { NEW_CHAT } from "@/lib/chats";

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

/**
 * The red branch's card. Plan opens a new chat with its failed checks prefilled in the composer, editable, and starts
 * nothing: the person's Send does (docs/spec/ui-chats.md, A chat on a task or a gate). With the person's agent, its
 * prompt holds them.
 */
function RedBranchCard({ need, project }: { need: Need; project: string }) {
  const navigate = useNavigate();
  const checks = need.body.replace(/\s*This item leaves the inbox[^\n]*$/, "");
  const message = `${need.title}. Find the cause and plan the fix.`;
  const plan = useAgentStart({
    label: "Plan",
    project,
    chat: { chat: "plan", message, attached: { source: "the failed checks", text: checks } },
    inFact: () => {
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project, key: NEW_CHAT },
        state: { message: `${message}\n\n${checks}` },
      });
    },
  });
  return (
    <NeedsYouCard reason="The default branch is red.">
      <AgentSplitButton label="Plan" start={plan} size="sm" variant="secondary" />
    </NeedsYouCard>
  );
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
      return <RedBranchCard need={need} project={project} />;
    default:
      return null;
  }
}
