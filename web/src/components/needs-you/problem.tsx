import { useNavigate } from "@tanstack/react-router";

import { CodeSpans } from "@/components/home/banners";
import { Resume, ToSettings, type Paused } from "@/components/home/problem-actions";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import type { Need } from "@/components/needs-you/need";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";
import { NEW_CHAT } from "@/lib/chats";

// The Inbox card of a project problem the API keeps or a project's runner sent (docs/spec/11-ui-and-notifications.md,
// Project problems): what it stops, and for an admin the banner's action. It leaves the inbox once its cause passes.

const RUNNER_FIXES: Record<string, (machine: string) => string> = {
  docker: (machine) => `start Docker on ${machine}`,
  secret: (machine) => `add the secret the error below names to the environment of ${machine}`,
  git: (machine) => `check that ${machine} reaches GitHub (its network, its git)`,
  filesystem: (machine) => `free disk space or fix the file system on ${machine}`,
};

/** `pool_paused:<project>:<pool key>:<case>`: the pool and how it was paused. */
function pauseOf(key: string): { pool: string; paused: Paused } {
  const [, , pool = "", paused] = key.split(":");
  return { pool, paused: paused === "pool_reserve" ? "pool_reserve" : "pool_paused" };
}

/** Plan a fix: a new chat whose first message is the red branch and its failed checks, sent only by Send. */
function PlanFix({ need, project }: { need: Need; project: string }) {
  const navigate = useNavigate();
  const checks = need.body.replace(/\s*This item leaves the inbox[^\n]*$/, "");
  const message = `${need.title}. Find the cause and plan the fix.\n\n${checks}`;
  return (
    <Button
      writes
      size="sm"
      variant="secondary"
      onClick={() => {
        void navigate({
          to: "/projects/$project/chats/$key",
          params: { project, key: NEW_CHAT },
          search: { message },
        });
      }}
    >
      <Icon name="ai" />
      Plan a fix
    </Button>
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
        <NeedsYouCard reason="Its runner pool is paused: no new task starts in it until it is resumed.">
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
    case "default_branch_red":
      // informational: it leaves the inbox once the branch is green again, whoever fixes it
      return (
        <NeedsYouCard reason="The default branch is red: its failed checks are listed above. This leaves the inbox once they pass.">
          <PlanFix need={need} project={project} />
        </NeedsYouCard>
      );
    default:
      return null;
  }
}
