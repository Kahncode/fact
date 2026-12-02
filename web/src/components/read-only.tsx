import type { ReactNode } from "react";

import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useAllowed, useReadOnly } from "@/lib/access";

// A call to action seen by a `read` viewer (`@/lib/access`): visible, disabled, and saying why in its tooltip (the public
// view's to an anonymous visitor, the viewer's to a signed-in one).

/** `children`, disabled, with the viewer's tooltip on a focusable wrapper (a disabled control takes no pointer). */
export function ReadOnlyHint({
  children,
  className,
}: {
  children: ReactNode;
  className?: string | undefined;
}) {
  const { hint } = useAllowed();
  return (
    <Tooltip content={hint}>
      <TooltipTarget className={className}>{children}</TooltipTarget>
    </Tooltip>
  );
}

/**
 * A control that changes the project, other than a `Button` (which takes `writes`): a switch, a select, a text a
 * person answers in. `children` gets whether it is off; a `read` viewer gets it with the tooltip.
 */
export function Writes({
  children,
  className,
}: {
  children: (readOnly: boolean) => ReactNode;
  /** The wrapper's classes, for a control that fills its row (`flex w-full flex-col`). */
  className?: string | undefined;
}) {
  const readOnly = useReadOnly();
  return readOnly ? (
    <ReadOnlyHint className={className}>{children(true)}</ReadOnlyHint>
  ) : (
    <>{children(false)}</>
  );
}
