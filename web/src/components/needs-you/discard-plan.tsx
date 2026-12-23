import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/**
 * The confirmation an answer on a held task's card asks for while the task's chat holds a plan, which it discards
 * (docs/spec/planning-sessions.md, An answer).
 */
export function DiscardPlan({
  action,
  runFollows = true,
  pending,
  onConfirm,
  onCancel,
}: {
  action: string;
  /** Whether a run of the task may follow, and read the conversation: never on a human task, nor after Drop. */
  runFollows?: boolean;
  pending: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <ConfirmDialog
      question="Discard the chat's plan?"
      deletes="The plan the task's chat holds is discarded, its spec changes with it, and the chat ends."
      stays={
        runFollows
          ? "The conversation stays, and the task's next run reads it."
          : "The conversation stays."
      }
      action={action}
      pending={pending}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  );
}
