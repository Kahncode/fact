import { Button } from "@/components/ui/button";

// The time range switch above the Insights charts and Home's Finished list: a few small buttons, the chosen one filled.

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
        <Button
          key={option}
          variant={option === value ? "secondary" : "outline"}
          size="sm"
          aria-pressed={option === value}
          onClick={() => {
            onChange(option);
          }}
        >
          {labels[option]}
        </Button>
      ))}
    </div>
  );
}
