import type { Schemas } from "@/api/client";
import { DEFAULT_ARM } from "@/lib/improve";

// The setups of New comparison's form (docs/spec/benchmarks.md, Comparisons): a variant or the default, each on a pool,
// one of them the reference. `pools` are the project's keys, the one its runs go to first at the top.

export type Setup = Schemas["Setup"];

export interface Setups {
  rows: readonly Setup[];
  /** The index of the one the others are compared with. */
  reference: number;
}

/** The setups with the reference the API would take: the default when it is there, else the first. */
export function referenced(rows: readonly Setup[]): Setups {
  const found = rows.findIndex(({ variant }) => variant === DEFAULT_ARM);
  return { rows, reference: Math.max(0, found) };
}

/**
 * What the form opens with: an experiment's default and `variants`, all on the first pool, so mixing pools is
 * deliberate; without one (`variants` undefined), the default on every pool.
 */
export function startSetups(
  variants: readonly string[] | undefined,
  pools: readonly string[],
): Setups {
  const [first] = pools;
  if (first === undefined) return referenced([]);
  if (variants) {
    return referenced([DEFAULT_ARM, ...variants].map((variant) => ({ variant, pool: first })));
  }
  return referenced(pools.length > 1 ? pools.map((pool) => ({ variant: DEFAULT_ARM, pool })) : []);
}

/** The setup Add setup adds: the first one not there yet, on the first pool while it can; undefined once all are. */
export function nextSetup(
  { rows }: Setups,
  variants: readonly string[],
  pools: readonly string[],
): Setup | undefined {
  return pools
    .flatMap((pool) => [DEFAULT_ARM, ...variants].map((variant) => ({ variant, pool })))
    .find(({ variant, pool }) => !rows.some((row) => row.variant === variant && row.pool === pool));
}

/** Without the setup at `index`; when it was the reference, another takes its place. */
export function withoutSetup({ rows, reference }: Setups, index: number): Setups {
  const left = rows.filter((_, at) => at !== index);
  if (index === reference) return referenced(left);
  return { rows: left, reference: index < reference ? reference - 1 : reference };
}

/** A past comparison's setups, less those on a variant or a pool the project no longer declares. */
export function setupsOf(
  from: Pick<Schemas["ComparisonOut"], "setups" | "reference">,
  variants: readonly string[],
  pools: readonly string[],
): Setups {
  const kept = from.setups.filter(
    ({ variant, pool }) =>
      pools.includes(pool) && (variant === DEFAULT_ARM || variants.includes(variant)),
  );
  const rows = kept.map(({ variant, pool }) => ({ variant, pool }));
  const reference = kept.findIndex(({ name }) => name === from.reference);
  return reference < 0 ? referenced(rows) : { rows, reference };
}
