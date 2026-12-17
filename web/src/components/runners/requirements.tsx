import { AgentInstalls } from "@/components/runners/agent-setup";
import { Code, External, OsTabs } from "@/components/runners/setup-parts";
import type { AgentId } from "@/lib/agents";
import { uvInstall } from "@/lib/runner-setup";
import type { MachineOs, RunType } from "@/lib/runners";

// Connect a runner's step 2 on the person's own computer (docs/spec/ui-settings.md, Connect a runner): what
// it needs per OS, Docker running when each task runs in a container, git, then uv and
// the agents, each with its official one-line install.

const GIT: Record<MachineOs, string> = {
  windows: "https://git-scm.com/downloads/win",
  macos: "https://git-scm.com/downloads/mac",
  linux: "https://git-scm.com/downloads/linux",
};

const DOCKER_DESKTOP = {
  name: "Docker Desktop",
  href: "https://www.docker.com/products/docker-desktop/",
};
const DOCKER: Record<MachineOs, { name: string; href: string }> = {
  windows: DOCKER_DESKTOP,
  macos: DOCKER_DESKTOP,
  linux: { name: "Docker", href: "https://docs.docker.com/engine/install/" },
};

export function Requirements({
  os,
  onOs,
  runType,
  agents,
}: {
  os: MachineOs;
  onOs: (os: MachineOs) => void;
  runType: RunType;
  agents: readonly AgentId[];
}) {
  return (
    <>
      <OsTabs os={os} onOs={onOs} />
      <ul aria-label="Requirements" className="flex list-disc flex-col gap-1 pl-5 text-sm">
        {runType === "docker" && (
          <li>
            <External href={DOCKER[os].href}>{DOCKER[os].name}</External>, running: each task runs
            in a container.
          </li>
        )}
        <li>
          <External href={GIT[os]}>git</External>
        </li>
        {runType === "local" && (
          <li>
            <External href="https://git-lfs.com">git LFS</External>
          </li>
        )}
        <li>uv, which installs the runner:</li>
      </ul>
      <Code text={uvInstall(os)} label="The uv install" />
      <AgentInstalls agents={agents} os={os} runType={runType} />
      <p className="text-xs text-muted-foreground">Then open a new terminal, so it finds them.</p>
    </>
  );
}
