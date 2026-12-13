import { useContext, type ComponentProps } from "react";

import { FieldState, fieldVariants } from "@/components/ui/field";
import { cn } from "@/lib/utils";

// A multi-line field (docs/web/design/DESIGN.md, Components): the field recipe, its height its rows, resized
// vertically; invalid by `invalid` or by its `Field` (an error, past its limit).

export function Textarea({
  mono = false,
  invalid = false,
  className,
  ...props
}: ComponentProps<"textarea"> & { mono?: boolean; invalid?: boolean }) {
  const state = useContext(FieldState);
  return (
    <textarea
      aria-invalid={invalid || state.invalid || undefined}
      {...props}
      className={cn(fieldVariants({ size: "area", mono }), "resize-y", className)}
    />
  );
}
