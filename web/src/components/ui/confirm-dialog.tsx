import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import type { IconName } from "@/lib/icons";

// The one confirmation (docs/design/components.md, `Button`, Destructive actions): only an action that deletes what
// cannot be got back asks first (Discard a planning draft, Abandon a project's setup), and Stop comparison, which ends
// many runs at once; nothing else. It holds the question, what the action
// deletes and what stays, a secondary Cancel and a destructive button naming the action (with its icon), never OK.

export function ConfirmDialog({
  question,
  deletes,
  stays,
  action,
  icon = "delete",
  pending = false,
  onConfirm,
  onCancel,
}: {
  /** The title, a question: "Discard this draft?" */
  question: string;
  /** What the action deletes, which cannot be got back. */
  deletes: ReactNode;
  /** What stays. */
  stays: ReactNode;
  /** The destructive button's label, naming the action: "Discard draft". */
  action: string;
  /** The destructive button's icon, when it deletes nothing (Stop comparison). */
  icon?: IconName;
  pending?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <Dialog title={question} onClose={onCancel}>
      <div className="flex flex-col gap-2 text-sm">
        <p>{deletes}</p>
        <p className="text-muted-foreground">{stays}</p>
      </div>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
        <Button writes variant="destructive" pending={pending} onClick={onConfirm}>
          <Icon name={icon} />
          {action}
        </Button>
      </div>
    </Dialog>
  );
}
