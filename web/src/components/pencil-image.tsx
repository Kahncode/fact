import type { CSSProperties } from "react";

import { type PencilName, pencilMask, type PencilLayer } from "@/lib/pencil";
import { cn } from "@/lib/utils";

// A generated pencil image (docs/design/pencil-images.md, Pencil images): two masks `scripts/pencil_masks.py` made from
// its source, stacked, the accent filled with `--sage` and the pencil over it with `--ink`. The page's tokens colour
// it, so it follows the theme (in dark, light pencil on dark paper) and any token change, with no square behind it. The
// masks are framed to the drawing, so each is fitted whole in its box (`contain`) and centred: the drawing touches the
// box on its longer side, with no generated margin around it.

const FILL: Record<PencilLayer, string> = { accent: "var(--sage)", line: "var(--ink)" };

function layerStyle(name: PencilName, layer: PencilLayer): CSSProperties {
  const image = `url("${pencilMask(name, layer)}")`;
  return {
    backgroundColor: FILL[layer],
    maskImage: image,
    maskSize: "contain",
    maskPosition: "center",
    maskRepeat: "no-repeat",
    WebkitMaskImage: image,
    WebkitMaskSize: "contain",
    WebkitMaskPosition: "center",
    WebkitMaskRepeat: "no-repeat",
  };
}

/**
 * A pencil image fitted in its box, sized by `className` (square unless it sets both sides). With `alt` it is an image
 * of that name; without, it is decorative and hidden from assistive technology.
 */
export function PencilImage({
  name,
  alt,
  className,
}: {
  name: PencilName;
  alt?: string | undefined;
  className?: string | undefined;
}) {
  const label = alt ? { role: "img", "aria-label": alt } : { "aria-hidden": true };
  return (
    <span
      {...label}
      data-pencil={name}
      className={cn("relative inline-block aspect-square shrink-0 select-none", className)}
    >
      {(["accent", "line"] as const).map((layer) => (
        <span
          key={layer}
          data-pencil-layer={layer}
          className="absolute inset-0"
          style={layerStyle(name, layer)}
        />
      ))}
    </span>
  );
}
