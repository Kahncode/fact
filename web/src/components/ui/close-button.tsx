import type { ComponentProps } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";

// The one close button (a panel, a dialog): the close icon alone, borderless (ghost), at the top right of what it
// closes, named for assistive technology; no tooltip, as the icon says it (and a dialog focuses it on opening). Icon buttons follow one
// rule: in a header or the page's chrome they are ghost, without a border; only controls floating over a canvas (the
// graph's zoom and follow) take a border and a shadow, to stand off what is drawn under them.

export function CloseButton({
  label,
  ...props
}: { label: string } & Omit<ComponentProps<"button">, "children">) {
  return (
    <Button variant="ghost" size="icon-sm" aria-label={label} {...props}>
      <Icon name="close" />
    </Button>
  );
}
