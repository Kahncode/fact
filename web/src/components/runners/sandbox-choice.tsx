import { Checkbox } from "@/components/ui/checkbox";
import type { RunType } from "@/lib/runners";

// Connect a runner's quiet choice (docs/spec/ui-settings.md, Connect a runner): tasks run in Docker unless the person
// says this machine runs them itself, which is each machine's own setting, never the pool's.

export function SandboxChoice({
  runType,
  onRunType,
}: {
  runType: RunType;
  onRunType: (runType: RunType) => void;
}) {
  const local = runType === "local";
  return (
    <>
      <Checkbox
        checked={local}
        onChange={(event) => {
          onRunType(event.target.checked ? "local" : "docker");
        }}
      >
        Run tasks without a sandbox
      </Checkbox>
      <p className="text-xs text-muted-foreground">
        {local
          ? "Agents and commands run on the machine itself and can reach whatever the runner's account can. Only for repositories you trust."
          : "Each task runs in its own Docker container. Go without only if the project needs the machine's own tools, such as a game engine, Xcode or a GPU."}
      </p>
    </>
  );
}
