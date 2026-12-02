import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { SpreadChart } from "@/components/insights/spread-chart";
import { CloseButton } from "@/components/ui/close-button";
import { Heading } from "@/components/ui/heading";
import { StatTile } from "@/components/ui/stat-tile";
import { Tooltip } from "@/components/ui/tooltip";
import { formatDuration } from "@/lib/format";
import { ATTEMPT_BUCKETS } from "@/lib/insights";
import { USAGE_HINTS } from "@/lib/usage";
import { cn } from "@/lib/utils";
import type { VersionLine } from "@/lib/workflow-versions";

// A workflow stage's panel (docs/spec/11-ui-and-notifications.md, Workflow dashboard, Stage panel), opened in the
// split view as the run page's step panel: the stage's time per run day by day (median and band, with the version
// lines), its runs by attempts, its totals and its four sorts of token.

type StageInsight = Schemas["StageInsight"];

/** "1.2K runs": the count in its compact form, then the word. */
function plural(n: number, one: string, many: string): ReactNode {
  return (
    <>
      <CompactNumber value={n} /> {n === 1 ? one : many}
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <Heading level="subsection">{title}</Heading>
      {children}
    </section>
  );
}

function Pairs({
  label,
  pairs,
}: {
  label: string;
  pairs: { term: string; value: ReactNode; hint?: string }[];
}) {
  return (
    <dl aria-label={label} className="grid grid-cols-2 gap-3 @lg:grid-cols-4">
      {pairs.map((pair) => (
        // the panel is narrow: a smaller value than the Stat style, so four fit a row
        <StatTile
          key={pair.term}
          as="dl"
          className="[&>dd]:text-lg"
          value={pair.value}
          label={
            // a term with a hint is underlined with dots, and its tooltip opens on hover and on focus
            <Tooltip content={pair.hint}>
              <span
                tabIndex={pair.hint ? 0 : undefined}
                className={cn(
                  pair.hint && "rounded-sm underline decoration-dotted underline-offset-4",
                )}
              >
                {pair.term}
              </span>
            </Tooltip>
          }
        />
      ))}
    </dl>
  );
}

function RunsByAttempts({ stage }: { stage: StageInsight }) {
  const largest = Math.max(1, ...ATTEMPT_BUCKETS.map((bucket) => stage.attempt_runs[bucket.key]));
  const repeated = stage.runs - stage.attempt_runs.once;
  return (
    <Section title="Runs by attempts">
      <ul aria-label="Runs by attempts" className="flex flex-col gap-1.5 text-sm">
        {ATTEMPT_BUCKETS.map((bucket) => {
          const runs = stage.attempt_runs[bucket.key];
          return (
            <li key={bucket.key} className="grid grid-cols-[7rem_1fr_3rem] items-center gap-2">
              <span className="text-muted-foreground">{bucket.label}</span>
              <span aria-hidden="true" className="h-2.5 rounded-sm bg-paper-sunken">
                <span
                  className={cn("block h-full rounded-sm", bucket.swatch)}
                  style={{ width: `${String((runs / largest) * 100)}%` }}
                />
              </span>
              <span className="text-right font-mono font-bold">
                <CompactNumber value={runs} />
              </span>
            </li>
          );
        })}
      </ul>
      <p className="text-sm text-muted-foreground">
        {plural(Math.max(0, repeated), "run", "runs")} ran it more than once
      </p>
    </Section>
  );
}

function Totals({ stage }: { stage: StageInsight }) {
  return (
    <Section title="Totals">
      <Pairs
        label="Totals"
        pairs={[
          {
            term: "Cost",
            value: (
              <CompactNumber
                value={stage.cost_usd}
                usd
                suffix={stage.cost_unknown_steps > 0 ? "+" : ""}
              />
            ),
          },
          { term: "Machine time", value: formatDuration(stage.machine_seconds) },
          {
            term: "Attempts",
            value: (
              <>
                <CompactNumber value={stage.attempts} /> (
                {plural(stage.retries, "repeat", "repeats")})
              </>
            ),
          },
          { term: "Failed runs", value: <CompactNumber value={stage.failed_runs} /> },
        ]}
      />
      {stage.cost_unknown_steps > 0 && (
        <p className="text-xs text-muted-foreground">
          {plural(stage.cost_unknown_steps, "step", "steps")} reported no cost
        </p>
      )}
    </Section>
  );
}

function Tokens({ stage }: { stage: StageInsight }) {
  return (
    <Section title="Tokens">
      <Pairs
        label="Tokens"
        pairs={[
          {
            term: "Uncached input",
            value: <CompactNumber value={stage.tokens.uncached_input} />,
            hint: USAGE_HINTS.uncachedInput,
          },
          {
            term: "Cache read",
            value: <CompactNumber value={stage.tokens.cache_read} />,
            hint: USAGE_HINTS.cacheRead,
          },
          {
            term: "Cache write",
            value: <CompactNumber value={stage.tokens.cache_write} />,
            hint: USAGE_HINTS.cacheWrite,
          },
          {
            term: "Output",
            value: <CompactNumber value={stage.tokens.output} />,
            hint: USAGE_HINTS.output,
          },
        ]}
      />
    </Section>
  );
}

export function StagePanel({
  stage,
  versions,
  picked,
  highlight,
  onPickVersion,
  onClose,
}: {
  stage: StageInsight;
  versions: readonly VersionLine[];
  picked: number | undefined;
  highlight: ((day: string) => boolean) | undefined;
  onPickVersion: (version: number) => void;
  onClose: () => void;
}) {
  return (
    <aside aria-label={`Stage ${stage.label}`} className="flex h-full min-w-0 flex-col gap-3 p-4">
      <div className="flex shrink-0 items-start justify-between gap-2">
        <div className="flex flex-col">
          <Heading level="section">{stage.label}</Heading>
          <p className="text-sm text-muted-foreground">
            Reached by {plural(stage.runs, "run", "runs")}
          </p>
        </div>
        <CloseButton label="Close the stage panel" onClick={onClose} className="-mt-1 -mr-1" />
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto">
        <SpreadChart
          title="Time per run, day by day"
          id={`stage-time-${stage.stage_id}`}
          days={stage.days.map((day) => ({ day: day.day, spread: day.seconds }))}
          versions={versions}
          picked={picked}
          highlight={highlight}
          onPickVersion={onPickVersion}
          level={3}
        />
        <RunsByAttempts stage={stage} />
        <Totals stage={stage} />
        <Tokens stage={stage} />
      </div>
    </aside>
  );
}
