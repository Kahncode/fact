import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { DrillLink } from "@/components/insights/drill-link";
import { FailedRuns } from "@/components/insights/failed-runs";
import { SpreadChart } from "@/components/insights/spread-chart";
import { DOLLARS } from "@/components/insights/spread-format";
import { CloseButton } from "@/components/ui/close-button";
import { Heading } from "@/components/ui/heading";
import { StatTile } from "@/components/ui/stat-tile";
import { Tooltip } from "@/components/ui/tooltip";
import type { DrillFilter, DrillScope } from "@/lib/drill";
import { formatDuration } from "@/lib/format";
import { ATTEMPT_BUCKETS, formatCost, formatShare, workflowShares } from "@/lib/insights";
import { USAGE_HINTS } from "@/lib/usage";
import { cn } from "@/lib/utils";
import type { VersionLine } from "@/lib/workflow-versions";

// A workflow stage's panel (docs/spec/11-ui-and-notifications.md, Workflow dashboard, Stage panel), opened in the
// split view as the run page's step panel: the stage's time and cost per run day by day (median and band, with the
// version lines, the cost's unknown days ringed), its runs by attempts (each row, and the runs that ran it more than
// once, a link to those runs), its totals in four tiles (cost, machine time, attempts and its share of the workflow:
// of the cost and the machine time of every stage in the response), its four sorts of token, then its newest failed runs (`FailedRuns`).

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
  pairs: { term: string; value: ReactNode; hint?: string; note?: ReactNode }[];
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
          note={pair.note}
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

/** The Runs filter of each attempts row: how many attempts the runs made at the stage. */
const ATTEMPTS: Record<(typeof ATTEMPT_BUCKETS)[number]["key"], DrillFilter> = {
  once: { attempts: 1 },
  twice: { attempts: 2 },
  three_times: { attempts: 3 },
  four_or_more: { min_attempts: 4 },
};

const ROW_LINK =
  "grid grid-cols-[7rem_1fr_3rem] items-center gap-2 rounded-xs px-1 -mx-1 hover:bg-paper-sunken focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";

function RunsByAttempts({ stage, scope }: { stage: StageInsight; scope: DrillScope }) {
  const largest = Math.max(1, ...ATTEMPT_BUCKETS.map((bucket) => stage.attempt_runs[bucket.key]));
  const repeated = stage.runs - stage.attempt_runs.once;
  return (
    <Section title="Runs by attempts">
      <ul aria-label="Runs by attempts" className="flex flex-col gap-1.5 text-sm">
        {ATTEMPT_BUCKETS.map((bucket) => {
          const runs = stage.attempt_runs[bucket.key];
          return (
            <li key={bucket.key}>
              <DrillLink
                {...scope}
                filter={{ stage: stage.stage_id, ...ATTEMPTS[bucket.key] }}
                title="Open these runs"
                className={cn(ROW_LINK, "hover:no-underline")}
              >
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
              </DrillLink>
            </li>
          );
        })}
      </ul>
      <p className="text-sm text-muted-foreground">
        <DrillLink
          {...scope}
          filter={{ stage: stage.stage_id, min_attempts: 2 }}
          className="rounded-xs text-sage-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          {plural(Math.max(0, repeated), "run", "runs")} ran it more than once
        </DrillLink>
      </p>
    </Section>
  );
}

function Totals({ stage, stages }: { stage: StageInsight; stages: readonly StageInsight[] }) {
  const share = workflowShares(stage, stages);
  const unknown = stage.cost_unknown_steps;
  return (
    <Section title="Totals">
      <Pairs
        label="Totals"
        pairs={[
          {
            term: "Cost",
            value: <CompactNumber value={stage.cost_usd} usd suffix={unknown > 0 ? "+" : ""} />,
            note: (
              <>
                {formatCost(stage.cost_per_run_usd, unknown)} per run
                {unknown > 0 && <>, {plural(unknown, "step", "steps")} reported no cost</>}
              </>
            ),
          },
          {
            term: "Machine time",
            value: formatDuration(stage.machine_seconds),
            note: `${formatDuration(stage.machine_seconds_per_run)} per run`,
          },
          {
            term: "Attempts",
            value: <CompactNumber value={stage.attempts} />,
            note: plural(stage.retries, "repeat", "repeats"),
          },
          {
            term: "Share of the workflow",
            value: formatShare(share.cost),
            hint: "The stage's share of the cost of every stage in the window (of the picked version's runs), and of their machine time",
            note: `${formatShare(share.time)} of the machine time`,
          },
        ]}
      />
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
  stages,
  versions,
  picked,
  highlight,
  onPickVersion,
  onClose,
  scope,
  now,
}: {
  stage: StageInsight;
  /** Every stage the response holds (the picked version's), for the stage's share of the workflow. */
  stages: readonly StageInsight[];
  versions: readonly VersionLine[];
  picked: number | undefined;
  highlight: ((day: string) => boolean) | undefined;
  onPickVersion: (version: number) => void;
  onClose: () => void;
  /** The workflow, version and range the panel's links and failed runs are of. */
  scope: DrillScope;
  now: Date;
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
        <SpreadChart
          title="Cost per run, day by day"
          id={`stage-cost-${stage.stage_id}`}
          days={stage.days.map((day) => ({
            day: day.day,
            spread: day.cost_usd,
            unknown: day.cost_unknown_runs,
          }))}
          versions={versions}
          picked={picked}
          highlight={highlight}
          onPickVersion={onPickVersion}
          level={3}
          format={DOLLARS}
        />
        <RunsByAttempts stage={stage} scope={scope} />
        <Totals stage={stage} stages={stages} />
        <Tokens stage={stage} />
        <FailedRuns stage={stage} scope={scope} now={now} />
      </div>
    </aside>
  );
}
