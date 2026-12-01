import { FilterChip } from "@/components/ui/filter-chip";

// The time range switch above the Insights charts and Home's Finished list: a few filter chips, the chosen one pressed.

export function RangeSwitch<T extends string>({
  options,
  labels,
  value,
  onChange,
  label = "Time range",
}: {
  options: readonly T[];
  labels: Record<T, string>;
  value: T;
  onChange: (value: T) => void;
  /** The group's accessible name. */
  label?: string;
}) {
  return (
    <div role="group" aria-label={label} className="flex gap-1">
      {options.map((option) => (
        <FilterChip
          key={option}
          pressed={option === value}
          onClick={() => {
            onChange(option);
          }}
        >
          {labels[option]}
        </FilterChip>
      ))}
    </div>
  );
}
