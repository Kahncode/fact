import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { ContentTabs } from "@/components/ui/content-tabs";
import type { MachineOs, RunType } from "@/lib/runners";

// Connect a runner's step 2 (docs/spec/11-ui-and-notifications.md, Connect a runner): what the machine needs, per OS:
// uv with its official one-line install, git, and Docker running for a machine that runs each task in a container. One
// that already runs a fact runner has uv and git, so it lists Docker alone. The OS picked also decides the paths step 3
// names.

const TABS = [
  { id: "windows", label: "Windows" },
  { id: "macos", label: "macOS" },
  { id: "linux", label: "Linux" },
] as const;

const UV_INSTALL: Record<MachineOs, string> = {
  windows: 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"',
  macos: "curl -LsSf https://astral.sh/uv/install.sh | sh",
  linux: "curl -LsSf https://astral.sh/uv/install.sh | sh",
};

const GIT: Record<MachineOs, { href: string; label: string }> = {
  windows: { href: "https://git-scm.com/downloads/win", label: "git-scm.com" },
  macos: { href: "https://git-scm.com/downloads/mac", label: "git-scm.com" },
  linux: { href: "https://git-scm.com/downloads/linux", label: "git-scm.com" },
};

const DOCKER: Record<MachineOs, { href: string; label: string; name: string }> = {
  windows: {
    href: "https://www.docker.com/products/docker-desktop/",
    label: "docker.com",
    name: "Docker Desktop",
  },
  macos: {
    href: "https://www.docker.com/products/docker-desktop/",
    label: "docker.com",
    name: "Docker Desktop",
  },
  linux: {
    href: "https://docs.docker.com/engine/install/",
    label: "docs.docker.com",
    name: "Docker",
  },
};

function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 text-sage-ink hover:underline"
    >
      {children}
      <Icon name="external" className="size-3.5" />
    </a>
  );
}

export function Requirements({
  os,
  onOs,
  runType,
  installed,
}: {
  os: MachineOs;
  onOs: (os: MachineOs) => void;
  runType: RunType;
  /** The machine already runs a fact runner. */
  installed: boolean;
}) {
  const docker = DOCKER[os];
  return (
    <div className="flex flex-col gap-2">
      <ContentTabs label="Operating system" tabs={TABS} value={os} onChange={onOs} />
      {installed && runType === "local" ? (
        <p className="text-sm text-muted-foreground">Nothing more: its runner has what it needs.</p>
      ) : (
        <ul aria-label="Requirements" className="flex list-disc flex-col gap-1 pl-5 text-sm">
          {!installed && (
            <>
              <li>
                <strong>uv</strong>: <code className="break-all">{UV_INSTALL[os]}</code>
              </li>
              <li>
                <strong>git</strong>: <External href={GIT[os].href}>{GIT[os].label}</External>
              </li>
            </>
          )}
          {runType === "docker" && (
            <li>
              <strong>{docker.name}</strong>, running (this machine runs each task in a container):{" "}
              <External href={docker.href}>{docker.label}</External>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
