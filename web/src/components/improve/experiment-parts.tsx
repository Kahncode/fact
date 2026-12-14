import type { Schemas } from "@/api/client";
import { Change } from "@/components/improve/benchmark-cells";
import { StatusChip, Tag } from "@/components/ui/chip";
import { armShares, change, comparedArms, TOO_FEW } from "@/lib/improve";
import type { Status } from "@/lib/status";

// The pieces the Experiments view and an experiment's page share (docs/spec/21-experiments-and-benchmarks.md,
// Experiments): its arms with their shares, a measure's change from the default arm to a variant, and its latest
// report's recommendation.

type Experiment = Schemas["ExperimentOut"];
type Recommendation = Schemas["ReportOut"]["recommendation"];

const RECOMMENDATIONS: Record<Recommendation, { status: Status; label: string }> = {
  continue: { status: "running", label: "Continue" },
  ship: { status: "passed", label: "Ship" },
  stop: { status: "failed", label: "Stop" },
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

/** A measure's change from the default arm to the variant; "too few" while either arm has fewer than `TOO_FEW` runs. */
export function MeasureChange({
  experiment,
  measure,
}: {
  experiment: Experiment;
  measure: string;
}) {
  const { base, variant } = comparedArms(experiment);
  if (!base || !variant || base.runs < TOO_FEW || variant.runs < TOO_FEW) {
    return <span className="text-muted-foreground">too few</span>;
  }
  return (
    <Change
      fraction={change(base.measures?.[measure]?.median, variant.measures?.[measure]?.median)}
    />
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
