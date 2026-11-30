import type { ReactNode } from "react";

// A row of headline numbers (docs/spec/11-ui-and-notifications.md, Insights): each tile is a group named by its
// label, its value in bold mono, and a note under it. Six tiles fill one row on a wide window, three or two narrower.

export interface Tile {
  label: string;
  value: string;
  note?: ReactNode;
}

export function StatTiles({ tiles }: { tiles: readonly Tile[] }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {tiles.map((tile) => (
        <div
          key={tile.label}
          role="group"
          aria-label={tile.label}
          className="flex flex-col gap-1 rounded-md border bg-card px-3 py-2"
        >
          <span className="text-xs text-muted-foreground">{tile.label}</span>
          <span className="font-mono text-2xl font-bold">{tile.value}</span>
          {tile.note && <span className="text-xs text-muted-foreground">{tile.note}</span>}
        </div>
      ))}
    </div>
  );
}
