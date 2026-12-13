import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { FilterChip } from "@/components/ui/filter-chip";
import { insightsChips, withoutChip } from "@/lib/insights-chips";
import type { RunsSearch } from "@/lib/runs-search";

// What an Insights link opened the Runs page with (docs/spec/11-ui-and-notifications.md, Insights navigation,
// drill-down and numbers): a "From Insights" row of the filters it set, each a pressed filter chip that a click removes,
// and Clear filters at the right. The workflow, which every Insights link of a workflow carries, joins them.

export function FromInsights({
  search,
  onSearchChange,
}: {
  search: RunsSearch;
  onSearchChange: (search: RunsSearch) => void;
}) {
  const chips = insightsChips(search);
  if (chips.length === 0) return null;
  return (
    <Callout
      tone="attention"
      icon={null}
      actions={
        <Button
          variant="link"
          size="sm"
          onClick={() => {
            onSearchChange(chips.reduce((left, chip) => withoutChip(left, chip.key), search));
          }}
        >
          Clear filters
        </Button>
      }
    >
      <div role="group" aria-label="From Insights" className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-ink">From Insights</span>
        {chips.map((chip) => (
          <FilterChip
            key={chip.key}
            pressed
            aria-label={`Remove ${chip.label}: ${chip.value}`}
            onClick={() => {
              onSearchChange(withoutChip(search, chip.key));
            }}
          >
            {chip.label} <b className="font-mono">{chip.value}</b>
            <Icon name="close" />
          </FilterChip>
        ))}
      </div>
    </Callout>
  );
}
