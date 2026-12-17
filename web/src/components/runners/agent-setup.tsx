import { Code } from "@/components/runners/setup-parts";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { AGENTS, PI_PROVIDERS, agentsOf, agentsToInstall, type AgentId } from "@/lib/agents";
import type { MachineOs, RunType } from "@/lib/runners";

// Connect a runner's agents (docs/spec/ui-settings.md, Connect a runner): which the runner is set up for, the
// project's own always among them, and their installs.

export function PickAgents({
  secrets,
  picked,
  onPicked,
  piKey,
  onPiKey,
  runType,
}: {
  /** The secret names the project's harnesses reference. */
  secrets: readonly string[];
  picked: readonly AgentId[];
  onPicked: (agents: AgentId[]) => void;
  piKey: string;
  onPiKey: (secret: string) => void;
  runType: RunType;
}) {
  const used = agentsOf(secrets);
  return (
    <>
      <fieldset className="flex flex-col items-start gap-2">
        <legend className="sr-only">Agents</legend>
        {AGENTS.map(({ id, label }) => (
          <Checkbox
            key={id}
            checked={picked.includes(id)}
            disabled={used.includes(id)}
            onChange={(event) => {
              onPicked(event.target.checked ? [...picked, id] : picked.filter((p) => p !== id));
            }}
          >
            {label}
            {used.includes(id) && (
              <span className="text-xs text-muted-foreground">used by this project</span>
            )}
          </Checkbox>
        ))}
      </fieldset>
      {picked.includes("pi") && !used.includes("pi") && (
        <Field label="Pi's model provider" className="max-w-60">
          <Select
            value={piKey}
            onChange={(event) => {
              onPiKey(event.target.value);
            }}
          >
            {PI_PROVIDERS.map(({ secret, label }) => (
              <option key={secret} value={secret}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <p className="text-xs text-muted-foreground">
        {runType === "docker"
          ? "Tasks run in a container, and fact's sandbox image has all three. The next steps set up what each needs to sign in."
          : "Tasks run on the machine itself, so the next steps install each one and set up what it needs to sign in."}{" "}
        The project&apos;s workflows decide which agent does what.
      </p>
    </>
  );
}

/** Each agent's install to copy; nothing when the machine needs none. */
export function AgentInstalls({
  agents,
  os,
  runType,
}: {
  agents: readonly AgentId[];
  os: MachineOs;
  runType: RunType;
}) {
  return agentsToInstall(agents, runType).map(({ id, label, install }) => (
    <div key={id} className="flex flex-col gap-2">
      <p className="text-sm">
        {label}
        {runType === "docker" && ", to make its token"}, if it is not there yet:
      </p>
      <Code text={install[os]} label={`The ${label} install`} />
    </div>
  ));
}
