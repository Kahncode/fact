import { CompactNumber } from "@/components/compact-number";
import { DetailRow } from "@/components/run/detail-row";
import { usageCost, type RouteRow, type StepRow } from "@/components/run/usage-rows";
import { Icon } from "@/components/icons";
import { Tooltip } from "@/components/ui/tooltip";
import { formatDuration } from "@/lib/format";
import { freshIn, NONE, USAGE_HINTS, type Usage } from "@/lib/usage";

// A run's usage on a narrow window (docs/spec/ui-runs.md, On a narrow window): the usage tables' rows as items, each
// with its harness and model, turns, peak context, cost and time, opening to its token columns; the total last.

function count(value: number | null) {
  return value ? <CompactNumber value={value} /> : NONE;
}

const TOKENS: readonly { term: string; hint: string; of: (usage: Usage) => number }[] = [
  { term: "Uncached input", hint: USAGE_HINTS.uncachedInput, of: freshIn },
  { term: "Cache read", hint: USAGE_HINTS.cacheRead, of: (usage) => usage.cacheRead },
  { term: "Cache write", hint: USAGE_HINTS.cacheWrite, of: (usage) => usage.cacheWrite },
  { term: "Output", hint: USAGE_HINTS.output, of: (usage) => usage.tokensOut },
];

/** A row's name: a step's with its attempt after the first, or the harness and model. */
function nameOf(row: StepRow | RouteRow): string {
  if (!("label" in row)) return row.id;
  if (!row.step) return row.label;
  const attempt = row.usage.attempt > 1 ? `, attempt ${String(row.usage.attempt)}` : "";
  return `${row.label}${attempt}${row.usage.partial ? " (cut short)" : ""}`;
}

/** What ran it, on the muted line: a step's harness and model with what its row notes of the models, or what a route's row says. */
function routeOf(row: StepRow | RouteRow): string | null {
  if (!("label" in row)) return row.ran;
  return [row.usage.route, row.note].filter(Boolean).join(" · ") || null;
}

function Item({ row }: { row: StepRow | RouteRow }) {
  const { usage } = row;
  const ran = routeOf(row);
  const summed = !("label" in row) || !row.step;
  return (
    <li>
      <details className="group/item">
        <summary className="flex min-h-13 cursor-pointer list-none items-center gap-2 px-4 py-2 text-sm outline-none select-none focus-visible:ring-[3px] focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
          <span className="min-w-0 flex-1">
            <span className="block font-medium wrap-anywhere">{nameOf(row)}</span>
            <span className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
              {ran && <span className="wrap-anywhere">{ran}</span>}
              {usage.turns !== null && <span>{count(usage.turns)} turns</span>}
              {usage.peakContext !== null && <span>peak {count(usage.peakContext)}</span>}
            </span>
          </span>
          <span className="shrink-0 text-right">
            <span className="block font-mono font-semibold">{usageCost(usage, summed)}</span>
            <span className="block font-mono text-xs text-muted-foreground">
              {usage.durationS === null ? "running" : formatDuration(usage.durationS)}
            </span>
          </span>
          <Icon
            name="more"
            className="text-ink-muted transition-transform group-open/item:rotate-90"
          />
        </summary>
        <dl className="px-4 pb-3 text-sm">
          {TOKENS.map(({ term, hint, of }) => (
            <DetailRow
              key={term}
              term={
                <Tooltip content={hint}>
                  <span tabIndex={0} className="underline decoration-dotted underline-offset-4">
                    {term}
                  </span>
                </Tooltip>
              }
            >
              <span className="font-mono">{count(of(usage))}</span>
            </DetailRow>
          ))}
        </dl>
      </details>
    </li>
  );
}

export function UsageList({
  rows,
  all,
}: {
  rows: readonly (StepRow | RouteRow)[];
  /** Every step summed. */
  all: StepRow;
}) {
  return (
    <ul aria-label="Usage" className="-mx-4 -mb-3 divide-y border-t first:-mt-3 first:border-t-0">
      {rows.map((row) => (
        <Item key={row.id} row={row} />
      ))}
      <Item row={all} />
    </ul>
  );
}
