import { useState } from "react";

import { useAbandon } from "@/api/onboarding-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

// Abandon a project's setup (docs/spec/onboarding.md, What the page shows), there until it is live: it asks to confirm,
// then deletes the project as Delete project does. Nothing ran, so nothing is left, and the name is free again.

export function AbandonButton({
  project,
  onAbandoned,
}: {
  project: string;
  onAbandoned: () => Promise<void>;
}) {
  const abandon = useAbandon(project, onAbandoned);
  const [confirming, setConfirming] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button
        writes
        type="button"
        variant="secondary"
        onClick={() => {
          setConfirming(true);
        }}
      >
        <Icon name="delete" />
        Abandon
      </Button>
      {confirming && (
        <ConfirmDialog
          question={`Abandon ${project}?`}
          deletes="The project is deleted from fact. This cannot be undone."
          stays="The repository stays as it is, with any pull request your agent opened."
          action={`Abandon ${project}`}
          pending={abandon.isPending}
          onCancel={() => {
            setConfirming(false);
          }}
          onConfirm={() => {
            abandon.mutate();
          }}
        />
      )}
      {abandon.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          Could not abandon: {abandon.error.message}
        </p>
      )}
    </div>
  );
}
