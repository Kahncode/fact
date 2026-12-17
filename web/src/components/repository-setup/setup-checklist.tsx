import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { StatusChip } from "@/components/ui/chip";
import {
  LABELS_CHECK,
  SETUP_STATUS,
  SETUP_STATUS_LABELS,
  type RepositorySetup,
} from "@/lib/repository-setup";

// One repository's setup checklist (docs/design/components.md, Components: SetupChecklist): a row per check with its
// status chip, title, message and the GitHub page to change it on. Advice only: fact changes no setting, so the one
// action a row may carry is fact's own label sync (`labelsAction`, on the labels row).

export function SetupChecklist({
  setup,
  labelsAction,
}: {
  setup: RepositorySetup;
  labelsAction?: ReactNode;
}) {
  return (
    <ul aria-label={`Setup checks of ${setup.full_name}`} className="flex flex-col divide-y">
      {(setup.checks ?? []).map((check) => (
        <li
          key={check.id}
          aria-label={check.title}
          className="flex flex-col gap-1.5 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-start sm:gap-3"
        >
          <StatusChip status={SETUP_STATUS[check.status]} size="sm" className="self-start">
            {SETUP_STATUS_LABELS[check.status]}
          </StatusChip>
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <span className="text-sm font-medium">{check.title}</span>
            <p className="reading text-sm break-words text-muted-foreground">{check.message}</p>
            <a
              href={check.link}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 self-start text-sm text-sage-ink hover:underline"
            >
              Open on GitHub
              <Icon name="external" className="size-3.5" />
            </a>
          </div>
          {check.id === LABELS_CHECK && labelsAction}
        </li>
      ))}
    </ul>
  );
}
