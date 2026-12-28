import type { Schemas } from "@/api/client";
import { Section } from "@/components/settings/fields";
import { Meter } from "@/components/ui/meter";
import { formatUsd } from "@/lib/format";

// Settings' Daily budget (docs/spec/ui-settings.md, Sections): what the project spent since 00:00 UTC of the
// `budget_usd_per_day` its `.fact/project.yaml` sets, and whether that holds it.

type Spend = NonNullable<Schemas["ProjectDetail"]["spend"]>;

/** Whether the budget holds the project. */
function budgetState(spend: Spend): string {
  if (spend.held) return "Reached: no new task starts and runs hold until 00:00 UTC.";
  if (spend.lifted) return "Lifted for today by an admin.";
  return "Resets at 00:00 UTC. Once it is reached, no new task starts and runs hold.";
}

export function BudgetSection({ project }: { project: Schemas["ProjectDetail"] }) {
  const spend = project.spend;
  if (!project.settings || !spend) return null;
  const budget = spend.budget_usd;
  const spent = formatUsd(spend.spent_usd);
  return (
    <Section title="Daily budget">
      {budget === null ? (
        <p>
          {spent} spent today{" "}
          <span className="text-sm text-muted-foreground">No budget is set: no limit.</span>
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          <p>
            {spent} of {formatUsd(budget)} spent today
          </p>
          <Meter
            label="Daily budget spent"
            share={Number(budget) > 0 ? Number(spend.spent_usd) / Number(budget) : 1}
            reached={spend.held}
          />
          <p className="text-sm text-muted-foreground">{budgetState(spend)}</p>
        </div>
      )}
    </Section>
  );
}
