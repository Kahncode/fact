import type { ReactNode } from "react";

import { StatTile } from "@/components/ui/stat-tile";

// A row of headline numbers (docs/spec/11-ui-and-notifications.md, Insights): each tile is a group named by its
// label, its value in the Stat style, and a note under it (`StatTile`). Six tiles fill one row on a wide window, three or two narrower.

export interface Tile {
  label: string;
  value: ReactNode;
  note?: ReactNode;
}

export function StatTiles({ tiles }: { tiles: readonly Tile[] }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {tiles.map((tile) => (
        <StatTile key={tile.label} label={tile.label} value={tile.value} note={tile.note} />
      ))}
    </div>
  );
}
