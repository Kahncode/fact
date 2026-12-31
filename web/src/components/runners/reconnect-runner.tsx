import { useQuery } from "@tanstack/react-query";
import { useId } from "react";

import { versionQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { Code } from "@/components/runners/setup-parts";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { CloseButton } from "@/components/ui/close-button";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import type { Runner } from "@/lib/runners";

// What a Disconnected runner's row opens (docs/spec/ui-settings.md, Runners): its token still works, so its machine
// only has to run the runner again. Set it up again opens Connect a runner with a new token in place of this one, for
// a machine that lost it.

export function ReconnectRunner({
  runner,
  onSetUpAgain,
  onClose,
}: {
  runner: Runner;
  onSetUpAgain: () => void;
  onClose: () => void;
}) {
  const titleId = useId();
  const local = useQuery(versionQuery).data?.local_factory; // its runner is `fact dev`'s, not a service
  return (
    <Surface aria-labelledby={titleId} role="region" className="flex flex-col gap-3">
      <div className="flex items-start justify-between gap-3">
        <Heading level="section" id={titleId}>
          Reconnect <span className="font-mono text-base">{runner.machine_id}</span>
        </Heading>
        <CloseButton label="Close" onClick={onClose} />
      </div>
      {runner.connected ? (
        <Callout tone="success" role="status">
          Connected: <code>{runner.machine_id}</code>.
        </Callout>
      ) : (
        <>
          <p className="text-sm">
            {runner.last_seen && (
              <>
                Last seen <RelativeTime value={runner.last_seen} />.{" "}
              </>
            )}
            The runner's token still works.{" "}
            {local
              ? "Start fact dev in your checkout of fact, on this machine:"
              : "Check that the machine is on and online, then start its runner there, signed in as the account the runner uses:"}
          </p>
          <Code text={local ? "uv run fact dev" : "fact runner start"} label="The start command" />
          <p className="text-sm">
            Still disconnected after a minute?{" "}
            {local ? (
              "The output of fact dev says what the runner misses."
            ) : (
              <>
                <code>fact runner status</code> says what the runner misses.
              </>
            )}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" size="sm" writes onClick={onSetUpAgain}>
              <Icon name="retry" />
              Set it up again
            </Button>
            <span className="text-xs text-muted-foreground">
              For a machine that was reset or lost its token: makes a new token, and this one stops
              working.
            </span>
          </div>
        </>
      )}
    </Surface>
  );
}
