import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import type { Column } from "@/lib/table";
import { USAGE_HINTS } from "@/lib/usage";

// The token columns of the Insights tables (per harness and model, per stage): the four parts billed at different
// rates, each explained once, in its header's tooltip.

type TokenTotals = Schemas["TokenTotals"];

export const NUMBER = { align: "right", className: "font-mono whitespace-nowrap" } as const;

/** The four token columns, each explained once in its header's tooltip. */
export function tokenColumns<T>(tokens: (row: T) => TokenTotals): Column<T>[] {
  const column = (id: keyof TokenTotals, header: string, hint: string): Column<T> => ({
    id,
    header,
    hint,
    cell: (row) => <CompactNumber value={tokens(row)[id]} />,
    sort: (row) => tokens(row)[id],
    ...NUMBER,
  });
  return [
    column("uncached_input", "Uncached input", USAGE_HINTS.uncachedInput),
    column("cache_read", "Cache read", USAGE_HINTS.cacheRead),
    column("cache_write", "Cache write", USAGE_HINTS.cacheWrite),
    column("output", "Output", USAGE_HINTS.output),
  ];
}
