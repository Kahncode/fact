import type { ComponentProps } from "react";

import { fieldVariants } from "@/components/ui/field";
import { cn } from "@/lib/utils";

// A multi-line field (docs/web/design/DESIGN.md, Components): the field recipe, its height its rows, resized
// vertically.

export function Textarea({
  mono = false,
  invalid = false,
  className,
  ...props
}: ComponentProps<"textarea"> & { mono?: boolean; invalid?: boolean }) {
  return (
    <textarea
      aria-invalid={invalid || undefined}
      {...props}
      className={cn(fieldVariants({ size: "area", mono }), "resize-y", className)}
    />
  );
}
