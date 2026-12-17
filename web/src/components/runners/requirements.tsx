import { Code, External, OsTabs } from "@/components/runners/setup-parts";
import { uvInstall } from "@/lib/runner-setup";
import type { MachineOs } from "@/lib/runners";

// Connect a runner's step 2 on the person's own computer (docs/spec/ui-settings.md, Connect a runner): what it needs
// before the command, per OS, with their official installs. The command checks the rest (Docker, the harnesses) itself.

const GIT: Record<MachineOs, string> = {
  windows: "https://git-scm.com/downloads/win",
  macos: "https://git-scm.com/downloads/mac",
  linux: "https://git-scm.com/downloads/linux",
};

export function Requirements({ os, onOs }: { os: MachineOs; onOs: (os: MachineOs) => void }) {
  return (
    <>
      <OsTabs os={os} onOs={onOs} />
      <ul aria-label="Requirements" className="flex list-disc flex-col gap-1 pl-5 text-sm">
        <li>
          <External href={GIT[os]}>git</External>
        </li>
        <li>uv, which installs the runner:</li>
      </ul>
      <Code text={uvInstall(os)} label="The uv install" />
      <p className="text-xs text-muted-foreground">Then open a new terminal, so it finds them.</p>
    </>
  );
}
