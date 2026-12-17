import { useState } from "react";

import { useAbandon } from "@/api/onboarding-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

// Abandon a project's setup (docs/spec/onboarding.md, The page), where planning has Discard: it asks to confirm, then
// deletes the project, whose name is free again, and closes its PR if the person leaves that ticked.

export function AbandonButton({
  project,
  hasPr,
  onAbandoned,
}: {
  project: string;
  /** Its PR is open: the dialog offers to close it. */
  hasPr: boolean;
  onAbandoned: () => void;
}) {
  const abandon = useAbandon(project);
  const [confirming, setConfirming] = useState(false);
  const [closePr, setClosePr] = useState(true);
  return (
    <>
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
          deletes="The project is deleted from fact, and its setup ends. This cannot be undone."
          stays={
            hasPr ? (
              <Checkbox
                checked={closePr}
                onChange={(event) => {
                  setClosePr(event.target.checked);
                }}
              >
                Also close the PR on GitHub
              </Checkbox>
            ) : (
              "The repository stays as it is."
            )
          }
          action={`Abandon ${project}`}
          pending={abandon.isPending}
          onCancel={() => {
            setConfirming(false);
          }}
          onConfirm={() => {
            abandon.mutate(hasPr && closePr, { onSuccess: onAbandoned });
          }}
        />
      )}
      {abandon.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          Could not abandon: {abandon.error.message}
        </p>
      )}
    </>
  );
}
