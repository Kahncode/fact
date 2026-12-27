import type { Schemas } from "@/api/client";
import { Change } from "@/components/improve/change";
import { StatusChip, Tag } from "@/components/ui/chip";
import { armChange, splitArms, type ArmChange } from "@/lib/arm-change";
import { armShares, change } from "@/lib/improve";
import type { Status } from "@/lib/status";

// The pieces the Experiments view and an experiment's page share (docs/spec/experiments.md,
// Experiments): its arms with their shares, a measure's change from the default arm to each variant, and its latest
// report's recommendation.

type Experiment = Schemas["ExperimentOut"];
type Recommendation = Schemas["ReportOut"]["recommendation"];

const RECOMMENDATIONS: Record<Recommendation, { status: Status; label: string }> = {
  continue: { status: "running", label: "Continue" },
  ship: { status: "passed", label: "Ship" },
  drop: { status: "failed", label: "Drop" },
};

export function ArmTags({ experiment }: { experiment: Experiment }) {
  return (
    <span className="flex flex-wrap gap-1">
      {armShares(experiment).map(({ arm, share }) => (
        <Tag key={arm} muted>
          {arm} {Math.round(share * 100)}%
        </Tag>
      ))}
    </span>
  );
}

/**
 * How a variant's measure stands against the default's: its change, or why none is shown (too few runs in either, or
 * two intervals that overlap, so the difference may be chance). From a median of 0, and between two
 * shares of the runs (83% to 61% is −22%), it is the difference itself.
 */
export function ArmChangeText({
  reading,
  better = "lower",
  format,
}: {
  reading: ArmChange;
  better?: "lower" | "higher" | "unknown";
  /** How the measure is written, for a change from 0. */
  format: (value: number) => string;
}) {
  if (reading.reading === "none") return null;
  if (reading.reading === "too_few" || reading.reading === "unclear")
    return (
      <span className="font-sans text-xs whitespace-nowrap text-muted-foreground">
        {reading.reading === "too_few" ? "too few runs" : "no clear change"}
      </span>
    );
  const { before, after } = reading;
  const difference = after - before;
  if (before === 0 || better === "higher")
    return (
      <Change fraction={difference} better={better}>
        {`${difference < 0 ? "−" : "+"}${format(Math.abs(difference))}`}
      </Change>
    );
  return <Change fraction={change(before, after)} better={better} />;
}

/** A measure's change from the default arm to each variant, a line per variant, named when there are several. */
export function MeasureChanges({
  experiment,
  measure,
  format,
}: {
  experiment: Experiment;
  measure: string;
  format: (value: number) => string;
}) {
  const { base, variants } = splitArms(experiment.arms);
  if (variants.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="inline-flex flex-col items-end">
      {variants.map((arm) => (
        <span key={arm.variant} className="inline-flex items-baseline gap-1.5">
          {variants.length > 1 && (
            <span className="text-xs text-muted-foreground">{arm.variant}</span>
          )}
          <ArmChangeText
            reading={armChange(base?.measures?.[measure], arm.measures?.[measure])}
            format={format}
          />
        </span>
      ))}
    </span>
  );
}

export function Recommendation({
  report,
  detail = true,
}: {
  report: Schemas["ReportOut"];
  /** Its confidence after it. */
  detail?: boolean;
}) {
  const shown = RECOMMENDATIONS[report.recommendation];
  return (
    <StatusChip status={shown.status} size="sm">
      {shown.label}
      {detail && ` · ${report.confidence}`}
    </StatusChip>
  );
}
