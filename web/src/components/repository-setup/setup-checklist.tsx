import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { StatusChip } from "@/components/ui/chip";
import { installUrlFrom, isInstallUrl, useHere } from "@/lib/github-install";
import {
  LABELS_CHECK,
  SETUP_STATUS,
  SETUP_STATUS_LABELS,
  type RepositorySetup,
} from "@/lib/repository-setup";

// One repository's setup checklist (docs/design/components.md, Components: SetupChecklist): a row per check with its
// status chip, title, message and the GitHub page to change it on. Advice only: fact changes no setting, so the one
// action a row may carry is fact's own label sync (`labelsAction`, on the labels row). A link to the App's install (the
// access row, for a repository it is not on) carries this page, so GitHub's return comes back here (lib/github-install.ts).

export function SetupChecklist({
  setup,
  labelsAction,
}: {
  setup: RepositorySetup;
  labelsAction?: ReactNode;
}) {
  const here = useHere();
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
              href={isInstallUrl(check.link) ? installUrlFrom(check.link, here) : check.link}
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
