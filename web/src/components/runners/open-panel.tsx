import { ConnectRunner } from "@/components/runners/connect-runner";
import { ReconnectRunner } from "@/components/runners/reconnect-runner";
import type { ReplacedToken } from "@/components/runners/use-connect-token";
import type { Runner } from "@/lib/runners";

// The panel a pool card has open above its table (docs/spec/ui-settings.md, Runners), from its button or from the row
// of a runner not connected.

/** The panel open in a card: Connect a runner, or how to start a runner (its token's id) again. */
export type Panel =
  | { reconnect?: undefined; replaces?: ReplacedToken; runType?: Runner["type"] }
  | { reconnect: number };

/** Bring a panel a row opened into view: it sits above the table, which may have scrolled past it. */
function show(panel: HTMLDivElement | null) {
  panel?.scrollIntoView({ block: "start" });
}

export function OpenPanel({
  project,
  pool,
  secrets,
  panel,
  runner,
  onPanel,
}: {
  project: string;
  pool: string;
  secrets: readonly string[];
  panel: Panel;
  /** The runner to reconnect, as the pools read has it now. */
  runner: Runner | undefined;
  onPanel: (panel: Panel | undefined) => void;
}) {
  const close = () => {
    onPanel(undefined);
  };
  if (panel.reconnect === undefined) {
    return (
      <div ref={panel.replaces && show}>
        <ConnectRunner
          project={project}
          pool={pool}
          runType={panel.runType ?? "docker"}
          secrets={secrets}
          replaces={panel.replaces}
          onClose={close}
        />
      </div>
    );
  }
  if (!runner) return null;
  const replaces = { id: panel.reconnect, name: runner.name ?? undefined };
  return (
    <div ref={show}>
      <ReconnectRunner
        runner={runner}
        onSetUpAgain={() => {
          onPanel({ replaces, runType: runner.type });
        }}
        onClose={close}
      />
    </div>
  );
}
