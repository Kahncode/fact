import type { ReactNode } from "react";

import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";

/**
 * The rest of a long list of task keys on one line (`foldKeys`): "+9 more", with the keys left out in its tooltip
 * (docs/design/components-product.md, Long lists of tasks). Nothing when none is left out.
 */
export function MoreKeys({
  keys,
  children,
  renderKey,
}: {
  keys: readonly string[];
  /** How "+9 more" looks where it is; plain text when left out. */
  children?: (words: string) => ReactNode;
  /** One key in the tooltip. */
  renderKey: (key: string) => ReactNode;
}) {
  if (keys.length === 0) return null;
  const words = `+${String(keys.length)} more`;
  return (
    <Tooltip
      content={
        <span className="flex max-h-60 flex-wrap gap-x-3 gap-y-1 overflow-y-auto">
          {keys.map((key) => (
            <span key={key} className="font-mono">
              {renderKey(key)}
            </span>
          ))}
        </span>
      }
    >
      <TooltipTarget className="whitespace-nowrap">{children?.(words) ?? words}</TooltipTarget>
    </Tooltip>
  );
}
