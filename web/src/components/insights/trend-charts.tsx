import type { Schemas } from "@/api/client";
import { ActionsChart } from "@/components/insights/actions-chart";
import { CostChart } from "@/components/insights/cost-chart";

// Cost per day and human actions per day (docs/spec/11-ui-and-notifications.md, Insights), in the trend chart frame
// (`trend-frame.tsx`): headline figures, a legend, and a plot drawn at its measured width.

/** Cost per day beside human actions per day, side by side on a wide window. */
export function TrendCharts({ insights }: { insights: Schemas["Insights"] }) {
  return (
    <div className="grid items-start gap-6 xl:grid-cols-2">
      <CostChart days={insights.cost_days} />
      <ActionsChart days={insights.action_days} />
    </div>
  );
}
