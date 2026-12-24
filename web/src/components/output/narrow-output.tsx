import { useState, type ReactNode } from "react";

import { OutputBarContext } from "@/components/output/output-bar";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Sheet, SheetItem } from "@/components/ui/sheet";
import type { IconName } from "@/lib/icons";

// A step's output on a narrow window (docs/spec/ui-runs.md, On a narrow window): seven tabs do not fit a row, so they
// are one button with the current one, opening a sheet with every tab that has something. Beside it, the shown tab's
// own actions (`OutputToolbar` puts its Search and Download there, through `OutputBarContext`). Under them the tab
// takes the height left and scrolls inside itself; what is `above` it scrolls with it when both do not fit.

interface OutputTab<T extends string> {
  id: T;
  label: string;
  icon: IconName;
  count: number | undefined;
}

function Count({ value }: { value: number | undefined }) {
  return value ? <span className="font-mono text-xs font-bold">{value}</span> : null;
}

function TabPicker<T extends string>({
  tabs,
  shown,
  onSelect,
}: {
  tabs: readonly OutputTab<T>[];
  shown: T;
  onSelect: (tab: T) => void;
}) {
  const [open, setOpen] = useState(false);
  const current = tabs.find((tab) => tab.id === shown);
  if (!current) return null;
  const close = () => {
    setOpen(false);
  };
  return (
    <>
      <Button
        variant="secondary"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`Output: ${current.label}`}
        className="h-11"
        onClick={() => {
          setOpen(true);
        }}
      >
        <Icon name={current.icon} />
        {current.label}
        <Count value={current.count} />
        <Icon name="picker" className="text-ink-muted" />
      </Button>
      <Sheet open={open} onClose={close} label="Output">
        {tabs.map((tab) => (
          <SheetItem
            key={tab.id}
            icon={tab.icon}
            current={tab.id === shown}
            count={<Count value={tab.count} />}
            onClick={() => {
              close();
              onSelect(tab.id);
            }}
          >
            {tab.label}
          </SheetItem>
        ))}
      </Sheet>
    </>
  );
}

export function NarrowOutput<T extends string>({
  tabs,
  shown,
  above,
  onSelect,
  children,
}: {
  tabs: readonly OutputTab<T>[];
  shown: T;
  above: ReactNode;
  onSelect: (tab: T) => void;
  children: ReactNode;
}) {
  const [bar, setBar] = useState<HTMLElement | null>(null);
  return (
    <section aria-label="Output" className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b px-4 pt-1 pb-3">
        <TabPicker tabs={tabs} shown={shown} onSelect={onSelect} />
        <div ref={setBar} className="flex items-center gap-2" />
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pt-3">
        {above}
        <div className="flex min-h-72 flex-1 flex-col pb-3 has-[[data-docked]]:pb-0">
          <OutputBarContext value={bar}>{children}</OutputBarContext>
        </div>
      </div>
    </section>
  );
}
