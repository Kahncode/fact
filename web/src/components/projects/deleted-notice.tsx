import { Callout } from "@/components/ui/callout";
import { CloseButton } from "@/components/ui/close-button";

/** Deleting a project lands on the home, or on New project when it was the last one, with this notice until dismissed. */
export function DeletedNotice({ project, onDismiss }: { project: string; onDismiss: () => void }) {
  return (
    <Callout
      role="status"
      tone="neutral"
      actions={<CloseButton label="Dismiss" onClick={onDismiss} />}
    >
      The project <span className="font-medium">{project}</span> was deleted.
    </Callout>
  );
}
