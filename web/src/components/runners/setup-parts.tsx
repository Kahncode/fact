import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { ContentTabs } from "@/components/ui/content-tabs";
import { CopyBox } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import type { MachineOs } from "@/lib/runners";

// The parts Connect a runner's steps share: the numbered step, a command to copy, a link out, the OS tabs.

export function Step({
  n,
  title,
  children,
}: {
  n: number;
  /** None for a step whose content has its own heading. */
  title?: string | undefined;
  children: ReactNode;
}) {
  return (
    <li className="flex gap-3">
      <span
        aria-hidden="true"
        className="flex size-6 shrink-0 items-center justify-center rounded-md border bg-card font-mono text-xs font-bold"
      >
        {n}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        {title && <Heading level="subsection">{title}</Heading>}
        {children}
      </div>
    </li>
  );
}

export function Code({ text, label }: { text: string; label: string }) {
  return (
    <CopyBox
      text={text}
      label={`Copy ${label.toLowerCase()}`}
      className="rounded-md border bg-paper-sunken px-3 py-2"
    >
      <pre aria-label={label} className="font-mono text-xs leading-5 break-all whitespace-pre-wrap">
        {text}
      </pre>
    </CopyBox>
  );
}

/** Beside a command whose token takes the place of one made before. */
export function ReplacedTokenNote() {
  return (
    <p className="text-sm">This command has a new token. The one made before no longer works.</p>
  );
}

export function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 text-sage-ink hover:underline"
    >
      {children}
      <Icon name="external" className="size-3.5" />
    </a>
  );
}

const TABS = [
  { id: "windows", label: "Windows" },
  { id: "macos", label: "macOS" },
  { id: "linux", label: "Linux" },
] as const;

export function OsTabs({ os, onOs }: { os: MachineOs; onOs: (os: MachineOs) => void }) {
  return <ContentTabs label="Operating system" tabs={TABS} value={os} onChange={onOs} />;
}
