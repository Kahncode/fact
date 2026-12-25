import { useId, type ReactNode } from "react";

import { NarrowOutput } from "@/components/output/narrow-output";
import { ContentTabs } from "@/components/ui/content-tabs";
import type { IconName } from "@/lib/icons";
import { useNarrow } from "@/lib/narrow";
import type { OutputTab } from "@/lib/output-tab";

// The bar of a step's output tabs, which is one button on a narrow window (`NarrowOutput`).

const TABS: Record<OutputTab, { label: string; icon: IconName }> = {
  prompt: { label: "Prompt", icon: "instruct" },
  inputs: { label: "Inputs", icon: "queue" },
  instructions: { label: "Instructions", icon: "user" },
  transcript: { label: "Transcript", icon: "agent" },
  log: { label: "Log", icon: "script" },
  files: { label: "Files edited", icon: "edit" },
  tasks: { label: "Tasks", icon: "tasks" },
  answer: { label: "Output", icon: "done" },
};

export function OutputTabs({
  tabs,
  shown,
  counts = {},
  above,
  onSelect,
  children,
}: {
  tabs: OutputTab[];
  shown: OutputTab;
  /** How many things a tab holds, in a narrow window's sheet. */
  counts?: Partial<Record<OutputTab, number>>;
  above: ReactNode;
  onSelect: (tab: OutputTab) => void;
  children: ReactNode;
}) {
  const id = useId();
  if (useNarrow()) {
    const options = tabs.map((name) => ({ id: name, ...TABS[name], count: counts[name] }));
    return (
      <NarrowOutput tabs={options} shown={shown} above={above} onSelect={onSelect}>
        {children}
      </NarrowOutput>
    );
  }
  return (
    <section aria-label="Output" className="flex min-h-0 flex-1 flex-col gap-2">
      <ContentTabs
        label="Output"
        tabs={tabs.map((name) => ({ id: name, label: TABS[name].label }))}
        value={shown}
        onChange={onSelect}
        tabId={(name) => `${id}-tab-${name}`}
        panelId={(name) => `${id}-panel-${name}`}
      />
      <div
        role="tabpanel"
        id={`${id}-panel-${shown}`}
        aria-labelledby={`${id}-tab-${shown}`}
        className="flex min-h-0 flex-1 flex-col"
      >
        {children}
      </div>
    </section>
  );
}
