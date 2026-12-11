import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useAbandon, useRestart } from "@/api/onboarding-queries";
import { Icon } from "@/components/icons";
import { StopForm } from "@/components/run/run-actions";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { CARD } from "@/components/ui/surface";
import { useAllowed } from "@/lib/access";
import { cn } from "@/lib/utils";

// The onboarding view's actions (docs/spec/12-integrations.md, Onboarding a project, Recovery): Stop while the run
// goes; once it ended, Restart (a new run of the same task, which picks up what the last one left on GitHub) and
// Abandon (the project deleted, its task closed, and the onboarding PR closed if the person asks). None of them is in
// the header's command box (`page-actions.ts`).

type Run = Schemas["RunDetail"];

function AbandonForm({
  project,
  hasPr,
  onAbandoned,
  onCancel,
}: {
  project: string;
  hasPr: boolean;
  onAbandoned: () => void;
  onCancel: () => void;
}) {
  const abandon = useAbandon(project);
  const [closePr, setClosePr] = useState(hasPr);
  return (
    <form
      aria-label="Abandon the onboarding"
      className={cn(CARD, "flex flex-col gap-2 p-3 text-sm")}
      onSubmit={(event) => {
        event.preventDefault();
        abandon.mutate(closePr, { onSuccess: onAbandoned });
      }}
    >
      <p>
        Abandon deletes the project <strong>{project}</strong> and closes its onboarding task. The
        name is free again.
      </p>
      <Checkbox
        checked={closePr}
        onChange={(event) => {
          setClosePr(event.target.checked);
        }}
      >
        Also close the onboarding PR on GitHub
      </Checkbox>
      {abandon.error && (
        <p role="alert" className="text-status-failed">
          {abandon.error.message}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" variant="destructive" size="sm" pending={abandon.isPending}>
          Abandon {project}
        </Button>
        <Button type="button" variant="secondary" size="sm" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

export function OnboardingActions({
  project,
  run,
  onAbandoned,
}: {
  project: string;
  /** The task's latest run; none when its start failed. */
  run: Run | undefined;
  onAbandoned: () => void;
}) {
  const [open, setOpen] = useState<"stop" | "abandon" | null>(null);
  // the onboarding run takes its access from the project: only its admins stop, restart or abandon it (abandoning
  // deletes the project), its other people read (`@/lib/access`)
  const { admin } = useAllowed();
  const [notice, setNotice] = useState<string>();
  const restart = useRestart(project);
  const going = run !== undefined && run.status !== "finished";
  const close = () => {
    setOpen(null);
  };
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap gap-2">
        {!admin ? null : going ? (
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setOpen("stop");
            }}
          >
            <Icon name="stop" />
            Stop
          </Button>
        ) : (
          <>
            <Button
              size="sm"
              pending={restart.isPending}
              onClick={() => {
                restart.mutate();
              }}
            >
              <Icon name="runs" />
              Restart
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setOpen("abandon");
              }}
            >
              <Icon name="delete" />
              Abandon
            </Button>
          </>
        )}
      </div>
      {open === "stop" && admin && run && (
        <StopForm
          runId={run.id}
          onDone={(message) => {
            close();
            setNotice(message);
          }}
        />
      )}
      {open === "abandon" && admin && (
        <AbandonForm
          project={project}
          hasPr={(run?.prs ?? []).some((pr) => pr.state !== "merged" && pr.state !== "closed")}
          onAbandoned={onAbandoned}
          onCancel={close}
        />
      )}
      {restart.error && (
        <p role="alert" className="text-sm text-status-failed">
          Could not restart the onboarding: {restart.error.message}
        </p>
      )}
      {notice && (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      )}
    </div>
  );
}
