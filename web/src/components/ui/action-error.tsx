import { reasonOf } from "@/api/refusal";
import { cn } from "@/lib/utils";

/**
 * Why an action was refused: a red line beside its button, nothing without an error. `what` is the action as "Could not
 * …" goes on ("drop the task"); without it the line is the error alone, where what was asked is plain. A page or a
 * section that could not load is `ErrorState` instead. `className` places the line: `basis-full` on a row of its own
 * under a wrapping row of buttons, `lg:text-right` under buttons at the right of a wide page.
 */
export function ActionError({
  error,
  what,
  className,
}: {
  error: Error | null | undefined;
  what?: string;
  className?: string;
}) {
  if (!error) return null;
  return (
    <p role="alert" className={cn("text-sm text-status-failed", className)}>
      {what ? `Could not ${what}: ${reasonOf(error)}` : error.message}
    </p>
  );
}
