import type { ReactNode } from "react";

import { DrillLink } from "@/components/insights/drill-link";
import { StatTile } from "@/components/ui/stat-tile";
import { Tooltip } from "@/components/ui/tooltip";
import type { DrillTarget } from "@/lib/drill";

// A row of headline numbers (docs/spec/11-ui-and-notifications.md, Insights), the one way a page shows stat tiles:
// each tile its label, its value in the Stat style and a note under it (`StatTile`). `page`: six tiles fill one row
// on a wide window, three or two narrower; `panel` (a narrow side panel): four or two, with the smaller value. A tile
// with runs behind it (`drill`) is a link to them, its value stretched over the whole tile; one with a `hint` has its
// label underlined with dots, its tooltip opening on hover and on focus.

export interface Tile {
  label: string;
  value: ReactNode;
  note?: ReactNode;
  /** What the label means, in its tooltip. */
  hint?: string | undefined;
  /** The runs behind the number, on the Runs page. */
  drill?: DrillTarget | undefined;
}

const LAYOUTS = {
  page: "grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6",
  panel: "grid grid-cols-2 gap-3 @lg:grid-cols-4",
} as const;

function TileLabel({ tile }: { tile: Tile }) {
  if (!tile.hint) return tile.label;
  return (
    <Tooltip content={tile.hint}>
      <span tabIndex={0} className="rounded-sm underline decoration-dotted underline-offset-4">
        {tile.label}
      </span>
    </Tooltip>
  );
}

function TileValue({ tile }: { tile: Tile }) {
  if (!tile.drill) return tile.value;
  return (
    <DrillLink
      {...tile.drill}
      title="Open the runs behind this number"
      className="after:absolute after:inset-0 focus-visible:outline-none"
    >
      {tile.value}
    </DrillLink>
  );
}

/**
 * The tiles in a row. With `label` they are one definition list of that name (each label a term, each value and
 * note a definition); without, each tile is a group named by its label.
 */
export function StatTiles({
  tiles,
  layout = "page",
  label,
}: {
  tiles: readonly Tile[];
  layout?: keyof typeof LAYOUTS;
  label?: string;
}) {
  const items = tiles.map((tile) => (
    <StatTile
      key={tile.label}
      as={label ? "dl" : "div"}
      size={layout === "panel" ? "sm" : "default"}
      linked={tile.drill !== undefined}
      label={<TileLabel tile={tile} />}
      name={tile.label}
      value={<TileValue tile={tile} />}
      note={tile.note}
    />
  ));
  return label ? (
    <dl aria-label={label} className={LAYOUTS[layout]}>
      {items}
    </dl>
  ) : (
    <div className={LAYOUTS[layout]}>{items}</div>
  );
}
