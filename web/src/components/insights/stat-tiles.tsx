import type { ReactNode } from "react";

import { DrillLink } from "@/components/insights/drill-link";
import { StatTile } from "@/components/ui/stat-tile";
import type { DrillTarget } from "@/lib/drill";

// A row of headline numbers (docs/spec/11-ui-and-notifications.md, Insights): each tile is a group named by its
// label, its value in the Stat style, and a note under it (`StatTile`). Six tiles fill one row on a wide window, three or two narrower.
// A tile with runs behind it (`drill`) is a link to them: its value is the link, stretched over the whole tile.

export interface Tile {
  label: string;
  value: ReactNode;
  note?: ReactNode;
  /** The runs behind the number, on the Runs page. */
  drill?: DrillTarget | undefined;
}

const LINKED_TILE =
  "relative hover:border-sage-ink has-[a:focus-visible]:ring-[3px] has-[a:focus-visible]:ring-ring/50";

export function StatTiles({ tiles }: { tiles: readonly Tile[] }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {tiles.map((tile) => (
        <StatTile
          key={tile.label}
          label={tile.label}
          className={tile.drill ? LINKED_TILE : ""}
          value={
            tile.drill ? (
              <DrillLink
                {...tile.drill}
                title="Open the runs behind this number"
                className="after:absolute after:inset-0 focus-visible:outline-none"
              >
                {tile.value}
              </DrillLink>
            ) : (
              tile.value
            )
          }
          note={tile.note}
        />
      ))}
    </div>
  );
}
